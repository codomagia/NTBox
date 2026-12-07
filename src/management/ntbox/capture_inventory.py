"""Evidence inventory, not an exporter or an automatic ownership classifier."""
import hashlib
import json
import ntpath
import uuid
from pathlib import Path


HIVES=('HKEY_CURRENT_USER', 'HKEY_LOCAL_MACHINE', 'HKEY_CLASSES_ROOT')


def file_identity(path):
    """Normalize only ordinary DOS/UNC names; never interpret device names."""
    if not isinstance(path,str) or not path or '\0' in path:
        return None
    for prefix in ('\\??\\', '\\DosDevices\\', '\\\\?\\'):
        if path.casefold().startswith(prefix.casefold()):
            path=path[len(prefix):]
            if path.casefold().startswith('unc\\'): path='\\\\'+path[4:]
            break
    drive,tail=ntpath.splitdrive(path)
    if not drive or not tail.startswith(('\\','/')) or drive.startswith('\\\\.'):
        return None
    if ':' in tail: return None  # Stream semantics need a separate export policy.
    return ntpath.normpath(path)


def identities(event):
    kind=event['event']
    if kind=='registry':
        key,value,view=event['key'],event['value'],event['view']
        if key is not None and not isinstance(key,str): raise ValueError('Invalid key')
        if value is not None and not isinstance(value,str): raise ValueError('Invalid value')
        if type(view) is not int or view not in (0,32,64): raise ValueError('Invalid view')
        if event['route'] not in ('host','unknown'): raise ValueError('Capture registry route must be host/unknown')
        raw=event.get('requested_native')
        if raw is not None and not isinstance(raw,str): raise ValueError('Invalid native name')
        complete=isinstance(key,str) and key.split('\\')[0] in HIVES and view in (32,64)
        resource=dict(kind=kind,key=key,value=value,view=view,identity_complete=complete)
        if not complete: resource.update(requested_native=raw,handle=event.get('handle'),pid=event['pid'])
        yield resource,None
    elif kind=='file':
        paths=event['paths']
        if not isinstance(paths,list) or not paths: raise ValueError('Missing file paths')
        for index,p in enumerate(paths):
            if p['route']!='direct': raise ValueError('Capture file route must be direct')
            requested,resolved=p['requested'],p['resolved']
            if any(x is not None and not isinstance(x,str) for x in (requested,resolved)):
                raise ValueError('Invalid file path')
            name=resolved
            if name is None and p.get('root_path') and requested and not ntpath.isabs(requested):
                root=file_identity(p['root_path'])
                if root: name=ntpath.join(root,requested)
            normal=file_identity(name)
            pattern=bool(normal and any(c in normal for c in '*?'))
            resource=dict(kind=kind,path=normal,pattern=pattern,identity_complete=normal is not None)
            if normal is None: resource.update(requested=requested,resolved=resolved,root_handle=p.get('root_handle'),pid=event['pid'])
            yield resource,index
    elif kind=='com':
        if event['route']!='host': raise ValueError('Capture COM route must be host')
        clsid=str(uuid.UUID(event['clsid'])).upper()
        uuid.UUID(event['iid'])
        yield dict(kind=kind,clsid='{'+clsid+'}',identity_complete=True),None
    else: raise ValueError('Unsupported event kind')


def analyze(paths):
    report=dict(version=1,purpose='capture-resource-review',sources=[],events=0,
                resources=[],issues=[],limits=[],empty_sources=[],trace_incomplete=False,
                coverage='existing-IAT-adapters-only',resource_bytes_captured=False)
    groups={}
    for path in sorted(set(paths)):
        data=path.read_bytes()
        source=len(report['sources'])
        report['sources'].append(dict(path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data)))
        if not data: report['empty_sources'].append(source)
        for number,raw in enumerate(data.splitlines(keepends=True),1):
            ref=dict(source=source,line=number)
            if not raw.endswith(b'\n'): report['issues'].append(dict(ref,error='Partial final line'))
            try:
                event=json.loads(raw.decode('utf-8'))
                if type(event.get('version')) is not int or event['version']!=1: raise ValueError('Unsupported version')
                if event.get('event')=='limit':
                    report['limits'].append(dict(ref,pid=event.get('pid'))); continue
                if event.get('mode')!='capture': raise ValueError('Not a Capture event')
                if type(event['pid']) is not int or not isinstance(event['api'],str): raise ValueError('Invalid process/API')
                result=event['result']
                domain='hresult' if event['event']=='com' else ('ntstatus' if event['api'].startswith('Nt') else 'win32')
                if result['domain']!=domain or type(result['success']) is not bool or type(result['code']) is not int:
                    raise ValueError('Invalid result')
                if not 0<=result['code']<=0xffffffff: raise ValueError('Status out of range')
                expected_success=result['code']==0 if domain=='win32' else result['code']<0x80000000
                if result['success']!=expected_success: raise ValueError('Status/success mismatch')
                # Validate the complete event before inserting any of its resources.
                resources=list(identities(event))
                for field in ('type','bytes'):
                    if field in event and (type(event[field]) is not int or not 0<=event[field]<=0xffffffff):
                        raise ValueError('Invalid '+field)
                report['events']+=1
                for resource,index in resources:
                    identity=json.dumps(resource,sort_keys=True,ensure_ascii=True).casefold()
                    if not resource['identity_complete']:
                        identity+=json.dumps(ref,sort_keys=True)  # Unknown handles can be recycled.
                    row=groups.get(identity)
                    if row is None:
                        row=dict(resource,decision='review',ownership='unclassified',successes=0,failures=0,evidence=[])
                        groups[identity]=row
                    row['successes' if result['success'] else 'failures']+=1
                    evidence=dict(ref,api=event['api'],pid=event['pid'],result=result)
                    for field in ('tid','time_utc_100ns','type','bytes','requested_native','paths','iid','flags','sequence'):
                        if field in event: evidence[field]=event[field]
                    if index is not None: evidence['path_index']=index
                    if event['event']=='registry': evidence.update(key=event['key'],value=event['value'],view=event['view'])
                    row['evidence'].append(evidence)
            except (ValueError,TypeError,KeyError,AttributeError) as error:
                report['issues'].append(dict(ref,error=str(error)))
    report['resources']=[groups[k] for k in sorted(groups)]
    for row in report['resources']:
        row['observed_successfully']=row['successes']>0
        # Even successful Delete/Close/metadata calls do not prove a dependency.
        row['export_requires_review']=True
    report['trace_incomplete']=bool(report['issues'] or report['limits'] or not report['events'])
    return report


def markdown(report):
    def cell(value):
        return json.dumps(value,ensure_ascii=True).replace('|','\\|').replace('<','&lt;').replace('>','&gt;').replace('[','\\[').replace(']','\\]')
    lines=['# Capture: ресурсы для проверки','',
        f"Событий: {report['events']}; ресурсов: {len(report['resources'])}; ошибок чтения: {len(report['issues'])}; лимитов: {len(report['limits'])}.",'',
        'Все решения — review. Успешное обращение не доказывает владение ресурсом или необходимость его экспорта. Байты ресурсов не захвачены.','',
        '| Вид | Ресурс | Значение | View | Успехи | Ошибки | Идентичность |',
        '| --- | --- | --- | ---: | ---: | ---: | --- |']
    for r in report['resources']:
        lines.append('| '+' | '.join((r['kind'],cell(r.get('key',r.get('path',r.get('clsid')))),cell(r.get('value')),
            str(r.get('view','')),str(r['successes']),str(r['failures']),'known' if r['identity_complete'] else 'unknown'))+' |')
    if report['trace_incomplete']: lines+=['','Журнал неполон: см. issues/limits в JSON.']
    return '\n'.join(lines)+'\n'


def rebase(inventory_path,source_root,output):
    """Regenerate an archived relative-path inventory; verify every original byte."""
    from copy import deepcopy
    from ntbox.capture_export import no_reparse
    inventory_path=Path(inventory_path).resolve();source_root=Path(source_root).resolve();output=Path(output).resolve()
    companion=output.with_suffix('.sources.json')
    if output.suffix.lower()!='.json' or output.exists() or companion.exists():raise ValueError('Expected new inventory .json and .sources.json')
    no_reparse(inventory_path);no_reparse(source_root)
    raw=inventory_path.read_bytes();original=json.loads(raw);paths=[]
    for entry in original['sources']:
        relative=entry['path'].replace('\\','/')
        if ntpath.isabs(relative):raise ValueError('Rebase requires relative archived source paths')
        path=(source_root/relative).resolve()
        if not path.is_relative_to(source_root):raise ValueError('Archived source escapes source root')
        no_reparse(path);paths.append(path)
    report=analyze(paths)
    if len(report['sources'])!=len(original['sources']):raise ValueError('Archived source list differs')
    for old,new in zip(original['sources'],report['sources']):
        if (old['sha256'],old['bytes'])!=(new['sha256'],new['bytes']):raise ValueError('Archived log bytes changed')
    expected=deepcopy(original);expected['sources']=report['sources']
    if report!=expected:raise ValueError('Archived inventory differs from regenerated evidence')
    if inventory_path.read_bytes()!=raw:raise ValueError('Archived inventory changed during replay')
    encoded=(json.dumps(report,ensure_ascii=True,indent=2)+'\n').encode('utf-8')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('xb') as stream:stream.write(encoded)
    provenance=dict(format='ntbox-capture-rebase',version=1,original_inventory=str(inventory_path),
        original_sha256=hashlib.sha256(raw).hexdigest(),source_root=str(source_root),
        regenerated_sha256=hashlib.sha256(encoded).hexdigest(),only_source_locations_changed=True)
    with companion.open('x',encoding='utf-8') as stream:json.dump(provenance,stream,indent=2)
    return dict(output=str(output),events=report['events'],resources=len(report['resources']),
        trace_incomplete=report['trace_incomplete'],artifacts=[str(output),str(companion)],active_profile_changed=False)
