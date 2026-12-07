"""Summarize registry observations without inferring dependency ownership."""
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
                    if event.get('version')!=1: raise ValueError('Unsupported version')
                    if event.get('event')=='limit':
                        report['limits'].append({'file':str(path),'line':number,'pid':event.get('pid')}); continue
                    if event.get('event')!='registry': raise ValueError('Expected registry event')
                    result=event['result']
                    if result['domain'] not in ('win32','ntstatus') or type(result['success']) is not bool or type(result['code']) is not int:
                        raise ValueError('Invalid result')
                    if event['view'] not in (0,32,64) or event['route'] not in ('virtual','host','unknown','invalid'):
                        raise ValueError('Invalid registry identity')
                    if not isinstance(event['api'],str) or type(event['pid']) is not int:
                        raise ValueError('Invalid process/API')
                    for field in ('key','value'):
                        if event[field] is not None and not isinstance(event[field],str): raise ValueError('Invalid '+field)
                    report['events']+=1
                    if result['success']: report['successes']+=1; continue
                    report['failures']+=1
                    group={name:event.get(name) for name in ('api','key','value','view','route','requested_native')}
                    group.update(domain=result['domain'],code=result['code'])
                    identity=json.dumps(group,ensure_ascii=True,sort_keys=True)
                    if identity not in groups: groups[identity]={**group,'count':0,'pids':set()}
                    groups[identity]['count']+=1; groups[identity]['pids'].add(event['pid'])
                except (ValueError,TypeError,KeyError,AttributeError) as error:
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
        return json.dumps(value,ensure_ascii=True).replace('|','\\|').replace('[','\\[').replace(']','\\]').replace('<','&lt;').replace('>','&gt;')
    lines=['# Обращения к реестру','',
           f"Файлов: {report['files']}; событий: {report['events']}; успешных: {report['successes']}; ошибок: {report['failures']}.",'',
           'Промах — кандидат на проверку; обязательность ресурса и полнота наблюдения не доказаны. Пустое имя значения означает default value; null — операцию над ключом.','',
           '| API | View | Источник | Статус | Число | Ключ | Значение |',
           '| --- | ---: | --- | --- | ---: | --- | --- |']
    for row in report['missing_candidates']:
        lines.append('| '+' | '.join((row['api'],str(row['view']),row['route'],f"{row['domain']}: 0x{row['code']:08x}",
            str(row['count']),cell(row['key'] or row['requested_native']),cell(row['value'])))+' |')
    if report['incomplete']: lines+=['','Журнал неполон: limits/issues в JSON-отчёте.']
    return '\n'.join(lines)+'\n'
