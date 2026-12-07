"""Summarize observed file calls; missing paths are candidates, not requirements."""
import json


def analyze(paths):
    report={'version':1,'files':0,'events':0,'successes':0,'failures':0,
            'limits':[],'issues':[],'missing_candidates':[],'other_failures':[]}
    groups={}
    for path in sorted(paths):
        report['files']+=1
        with path.open('rb') as stream:
            for number,raw in enumerate(stream,1):
                try:
                    event=json.loads(raw.decode('utf-8'))
                    if event.get('version')!=1: raise ValueError('Unsupported event version')
                    if event.get('event')=='limit':
                        report['limits'].append({'file':str(path),'line':number,'pid':event.get('pid')})
                        continue
                    if event.get('event')!='file': raise ValueError('Unknown event kind')
                    result=event['result']
                    if result['domain'] not in ('win32','ntstatus') or type(result['success']) is not bool or type(result['code']) is not int:
                        raise ValueError('Invalid result')
                    entries=event['paths']
                    if not isinstance(entries,list) or not entries or not all(isinstance(p,dict) for p in entries):
                        raise ValueError('Invalid paths')
                    if not isinstance(event['api'],str) or type(event['pid']) is not int:
                        raise ValueError('Invalid process/API')
                    report['events']+=1
                    if result['success']:
                        report['successes']+=1; continue
                    report['failures']+=1
                    group={'api':event['api'],'domain':result['domain'],'code':result['code'],
                           'phase':event.get('phase'),'paths':entries}
                    # Root handle addresses change across runs; root_path preserves context.
                    group['paths']=[{k:v for k,v in p.items() if k!='root_handle'} for p in entries]
                    key=json.dumps(group,ensure_ascii=True,sort_keys=True)
                    if key not in groups: groups[key]={**group,'count':0,'pids':set()}
                    groups[key]['count']+=1; groups[key]['pids'].add(event['pid'])
                except (ValueError,KeyError,TypeError,AttributeError,UnicodeError) as error:
                    report['issues'].append({'file':str(path),'line':number,'error':str(error)})
    for group in sorted(groups.values(),key=lambda g:(-g['count'],g['api'],g['code'])):
        group['pids']=sorted(group['pids'])
        missing=(group['domain']=='win32' and group['code'] in (2,3)) or (
                 group['domain']=='ntstatus' and group['code'] in (0xc0000034,0xc000003a))
        report['missing_candidates' if missing else 'other_failures'].append(group)
    report['incomplete']=bool(report['limits'] or report['issues'])
    return report


def markdown(report):
    def cell(value):
        text=json.dumps(value,ensure_ascii=False) if not isinstance(value,str) else value
        text=text.encode('utf-8','backslashreplace').decode('utf-8')
        return text.replace('\\','\\\\').replace('|','\\|').replace('\n','\\n').replace('\r','\\r').replace('\t','\\t').replace('[','\\[').replace(']','\\]').replace('<','&lt;').replace('>','&gt;')
    lines=['# Файловые обращения','',
           f"Файлов: {report['files']}; событий: {report['events']}; успешных: {report['successes']}; ошибок: {report['failures']}.",
           f"Лимитов: {len(report['limits'])}; ошибок чтения: {len(report['issues'])}.",'',
           'Ни один промах сам по себе не доказывает необходимость ресурса. Покрытие ограничено перехваченными API; режим failures скрывает успехи.',
           '', '## Кандидаты на отсутствующие ресурсы','',
           '| API | Статус | Число | Запрошенный путь | Разрешённый путь |',
           '| --- | --- | ---: | --- | --- |']
    for row in report['missing_candidates']:
        path=row['paths'][0]
        lines.append('| '+ ' | '.join((cell(row['api']),f"{row['domain']}: 0x{row['code']:08x}",str(row['count']),
                     cell(path.get('requested')),cell(path.get('resolved'))))+' |')
    if not report['missing_candidates']: lines+=['', 'Промахов не найдено среди записанных событий.']
    if report['incomplete']: lines+=['', 'Журнал неполон: изучите limits/issues в JSON-отчёте.']
    lines+=['', 'Прочие ошибки и все пути составных операций сохранены в JSON-отчёте.','']
    return '\n'.join(lines)
