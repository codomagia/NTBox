"""Explicit selection and read-only host export. Never installs or deletes resources."""
import ctypes as c
import ctypes.wintypes as w
from datetime import datetime,timezone
import hashlib
import json
import ntpath
from pathlib import Path
import stat
import uuid
from ntbox.capture_inventory import analyze,file_identity,HIVES


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): h.update(block)
    return h.hexdigest()


def under(path,prefix):
    path,prefix=path.casefold(),prefix.casefold().rstrip('\\')
    return path==prefix or path.startswith(prefix+'\\')


def policy_rules(policy):
    if set(policy)!= {'version','registry','files','com'} or type(policy['version']) is not int or policy['version']!=1:
        raise ValueError('Expected selection policy version 1 with registry/files/com arrays')
    rules={}
    for kind,field in [('registry','key_prefix'),('files','path_prefix'),('com','clsid')]:
        entries=policy[kind]
        if not isinstance(entries,list): raise ValueError('Policy rules must be arrays')
        rules[kind]=[]; seen=set()
        for e in entries:
            expected={field,'action','reason'}|({'view'} if kind=='registry' else set())
            if not isinstance(e,dict) or set(e)!=expected: raise ValueError('Invalid selection fields')
            if e['action'] not in ('include','exclude') or not isinstance(e['reason'],str) or not e['reason'].strip():
                raise ValueError('Explicit action and reason required')
            value=e[field]
            if not isinstance(value,str) or '\0' in value: raise ValueError('Invalid selection name')
            if kind=='registry':
                parts=value.split('\\')
                if parts[0] not in HIVES or len(parts)<2 or any(not p for p in parts): raise ValueError('Registry subtree required')
                if type(e['view']) is not int or e['view'] not in (32,64): raise ValueError('Explicit view required')
            elif kind=='files':
                value=file_identity(value)
                if value is None or any(x in value for x in '*?'): raise ValueError('Ordinary absolute file prefix required')
            else: value='{'+str(uuid.UUID(value)).upper()+'}'
            identity=(value.casefold(),e.get('view'))
            if identity in seen: raise ValueError('Duplicate selection rule')
            seen.add(identity); rules[kind].append(dict(e,**{field:value}))
    return rules


def select(inventory,policy):
    if policy.get('version')==2:return select_exact(inventory,policy)
    rules=policy_rules(policy); plan=[]
    for index,r in enumerate(inventory['resources']):
        kind=r['kind']; group='files' if kind=='file' else kind
        matches=[]
        if r['identity_complete']:
            for rule in rules[group]:
                if kind=='registry': matched=rule['view']==r['view'] and under(r['key'],rule['key_prefix'])
                elif kind=='file': matched=under(r['path'],rule['path_prefix'])
                else: matched=rule['clsid'].casefold()==r['clsid'].casefold()
                if matched: matches.append(rule)
        chosen=max(matches,key=lambda x:len(x.get('key_prefix',x.get('path_prefix',x.get('clsid','')))),default=None)
        decision=chosen['action'] if chosen else 'review'
        reason=chosen['reason'] if chosen else 'No explicit selection rule'
        blocked=None
        if decision=='include':
            if not r['observed_successfully']: blocked='No successful observation'
            elif kind=='file' and r['pattern']: blocked='Pattern requires explicit literal resources'
            elif kind=='com': blocked='Select physical registry entries and server files explicitly; COM activation is not a registration snapshot'
            elif kind=='registry' and r['key'].split('\\')[0]=='HKEY_CLASSES_ROOT':
                blocked='HKCR is merged: physical HKCU/HKLM Classes source must be selected separately'
        plan.append(dict(resource=index,decision=decision,reason=reason,rule=chosen,blocked=blocked))
    return plan


def resource_identity(resource):
    return {k:resource[k] for k in ('kind','key','value','view','path','clsid') if k in resource}


def select_exact(inventory,policy):
    """Exact observed resources; no prefix widening between values or files."""
    from ntbox.environment_sample import valid_hash
    if set(policy)!={'version','inventory_sha256','resources'} or type(policy['version']) is not int or not valid_hash(policy['inventory_sha256']):
        raise ValueError('Expected exact selection version 2')
    rows=policy['resources']
    if not isinstance(rows,list) or len(rows)!=len(inventory['resources']):raise ValueError('Exact selection resources differ')
    plan=[]
    for index,(row,resource) in enumerate(zip(rows,inventory['resources'])):
        if set(row)!={'resource','identity','decision','reason','expected'} or type(row['resource']) is not int or row['resource']!=index or row['identity']!=resource_identity(resource):
            raise ValueError('Exact selection identity differs')
        if row['decision'] not in ('include','exclude','review') or not isinstance(row['reason'],str) or not row['reason'].strip():raise ValueError('Invalid exact decision/reason')
        expected=row['expected']
        blocked=None
        if row['decision']=='include':
            if not resource['identity_complete'] or not resource['observed_successfully']:raise ValueError('Exact inclusion needs a complete successful identity')
            if resource['kind']=='registry':
                if resource['value'] is None or resource['view'] not in (32,64) or resource['key'].startswith('HKEY_CLASSES_ROOT\\'):raise ValueError('Exact inclusion requires a physical registry value/view')
                status='value'
            elif resource['kind']=='file' and not resource['pattern']:status='file'
            else:raise ValueError('Exact inclusion requires a file or physical registry value')
            if not isinstance(expected,dict) or set(expected)!=({'status','bytes','sha256','type'} if status=='value' else {'status','bytes','sha256'}) or expected['status']!=status:
                raise ValueError('Expected exact working fingerprint')
            if type(expected['bytes']) is not int or expected['bytes']<0 or not valid_hash(expected['sha256']):raise ValueError('Invalid exact working fingerprint')
            if status=='value' and (type(expected['type']) is not int or not 0<=expected['type']<=0xffffffff):raise ValueError('Invalid expected registry type')
        elif expected is not None:raise ValueError('Unselected resource must not have an expected fingerprint')
        plan.append(dict(resource=index,decision=row['decision'],reason=row['reason'],rule=None,blocked=blocked,expected=expected))
    return plan


def check_policy_binding(policy,inventory_hash):
    if policy.get('version')==2 and policy.get('inventory_sha256')!=inventory_hash:
        raise ValueError('Selection belongs to another inventory')


def checked_inventory(path):
    raw=path.read_bytes(); report=json.loads(raw.decode('utf-8'))
    if report.get('purpose')!='capture-resource-review': raise ValueError('Expected Capture inventory')
    sources=[Path(s['path']) for s in report['sources']]
    if analyze(sources)!=report: raise ValueError('Inventory or source logs changed; regenerate inventory')
    if report['trace_incomplete']: raise ValueError('Incomplete trace cannot be exported')
    return report,hashlib.sha256(raw).hexdigest()


def preview(inventory_path,policy_path):
    inventory,inventory_hash=checked_inventory(Path(inventory_path))
    raw=Path(policy_path).read_bytes()
    policy=json.loads(raw.decode('utf-8'));check_policy_binding(policy,inventory_hash)
    return dict(version=1,inventory_sha256=inventory_hash,policy_sha256=hashlib.sha256(raw).hexdigest(),
        results=select(inventory,policy))


class HostRegistry:
    """Raw Windows reads: Python string conversion must not change registry bytes."""
    def __init__(self):
        self.api=c.WinDLL('advapi32',use_last_error=True)
        self.api.RegOpenKeyExW.argtypes=[w.HKEY,w.LPCWSTR,w.DWORD,w.DWORD,c.POINTER(w.HKEY)]
        self.api.RegOpenKeyExW.restype=w.LONG
        self.api.RegQueryValueExW.argtypes=[w.HKEY,w.LPCWSTR,c.c_void_p,c.POINTER(w.DWORD),c.c_void_p,c.POINTER(w.DWORD)]
        self.api.RegQueryValueExW.restype=w.LONG
        self.api.RegCloseKey.argtypes=[w.HKEY]; self.api.RegCloseKey.restype=w.LONG

    def read(self,key,view,name):
        import winreg
        hive,sub=key.split('\\',1)
        if hive not in ('HKEY_LOCAL_MACHINE','HKEY_CURRENT_USER'): raise ValueError('Physical HKLM/HKCU key required')
        handle=w.HKEY(); access=winreg.KEY_QUERY_VALUE|(winreg.KEY_WOW64_32KEY if view==32 else winreg.KEY_WOW64_64KEY)
        status=self.api.RegOpenKeyExW(getattr(winreg,hive),sub,0,access,c.byref(handle))
        if status: raise OSError(status,'RegOpenKeyExW failed')
        try:
            if name is None: return None  # Preserve the selected empty key, not every value/subkey beneath it.
            def query():
                size=w.DWORD(); kind=w.DWORD()
                status=self.api.RegQueryValueExW(handle,name,None,c.byref(kind),None,c.byref(size))
                if status: raise OSError(status,'RegQueryValueExW size failed')
                if size.value>64*1024*1024: raise ValueError('Registry value exceeds 64 MiB export limit')
                data=c.create_string_buffer(max(1,size.value)); capacity=size.value
                status=self.api.RegQueryValueExW(handle,name,None,c.byref(kind),data,c.byref(size))
                if status or size.value>capacity: raise OSError(status or 234,'Registry value changed during read')
                return kind.value,data.raw[:size.value]
            first=query()
            if first!=query(): raise ValueError('Registry value changed during export')
            return first
        finally: self.api.RegCloseKey(handle)


def no_reparse(path):
    for part in reversed([path,*path.parents]):
        try: info=part.lstat()
        except FileNotFoundError: continue
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
            raise ValueError('Reparse points are not exportable: '+str(part))


def write_reg(snapshot):
    lines=['Windows Registry Editor Version 5.00','']
    for key in snapshot['keys']:
        if any(ch in key['path'] for ch in '\r\n[]'): raise ValueError('Key cannot be represented in REG')
        lines.append('['+key['path']+']')
        for v in key['values']:
            # All types, including malformed string payloads and unknown types, use exact hex bytes.
            if any(ch in v['name'] for ch in '\r\n'): raise ValueError('Value name cannot be represented in REG')
            name='@' if v['name']=='' else '"'+v['name'].replace('\\','\\\\').replace('"','\\"')+'"'
            lines.append(name+'=hex('+format(v['type'],'x')+'):'+','.join(v['data_hex'][i:i+2] for i in range(0,len(v['data_hex']),2)))
        lines.append('')
    return ('\r\n'.join(lines)+'\r\n').encode('utf-16')


def export(inventory_path,policy_path,destination,*,registry_snapshot=None):
    started=datetime.now(timezone.utc).isoformat()
    inventory_path=Path(inventory_path).absolute(); policy_path=Path(policy_path).absolute()
    inventory,inventory_hash=checked_inventory(inventory_path)
    policy_raw=policy_path.read_bytes(); policy=json.loads(policy_raw.decode('utf-8'))
    check_policy_binding(policy,inventory_hash)
    plan=select(inventory,policy)
    if not any(p['decision']=='include' for p in plan): raise ValueError('No resources explicitly included')
    snapshot_source=None
    if registry_snapshot is not None:
        from ntbox.registry_snapshot import SnapshotRegistry
        snapshot_path=Path(registry_snapshot).resolve();no_reparse(snapshot_path)
        raw=snapshot_path.read_bytes();saved=json.loads(raw)
        registry=SnapshotRegistry(saved)
        snapshot_source=dict(path=str(snapshot_path),sha256=hashlib.sha256(raw).hexdigest(),taken_utc=saved['taken_utc'])
        if any(item['decision']=='include' and inventory['resources'][item['resource']]['kind']=='file' for item in plan):
            raise ValueError('Registry snapshot contains no file bytes; file inclusion requires a separate saved file source')
    else:registry=HostRegistry()
    out=Path(destination).absolute(); no_reparse(out)
    if out.exists(): raise ValueError('Export destination already exists')
    out.mkdir(parents=True); (out/'INCOMPLETE').write_text('Export in progress; see manifest.json.\n',encoding='utf-8')
    keys={32:{},64:{}}; results=[]
    for item in plan:
        r=inventory['resources'][item['resource']]; result=dict(item,status='not-selected')
        if item['decision']=='include':
            try:
                if item['blocked']: raise ValueError(item['blocked'])
                if r['kind']=='registry':
                    record=registry.read(r['key'],r['view'],r['value'])
                    expected=item.get('expected')
                    if expected and (record is None or (record[0],len(record[1]),hashlib.sha256(record[1]).hexdigest())!=(expected['type'],expected['bytes'],expected['sha256'])):
                        raise ValueError('Registry resource changed since working sample')
                    k=keys[r['view']].setdefault(r['key'].casefold(),dict(path=r['key'],values=[]))
                    if record is not None:
                        kind,data=record; k['values'].append(dict(name=r['value'],type=kind,data_hex=data.hex()))
                        result.update(type=kind,bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
                elif r['kind']=='file':
                    source=Path(r['path']); no_reparse(source)
                    if source.is_dir():
                        if item.get('expected'):raise ValueError('Observed file became a directory')
                        # Exact observed directory only; never recursively harvest unobserved files.
                        target=out/'directories'/str(item['resource']); target.mkdir(parents=True)
                        result.update(target=target.relative_to(out).as_posix(),directory=True)
                    else:
                        if not source.is_file(): raise ValueError('Source is not a regular file')
                        before=digest(source); target=out/'files'/str(item['resource'])
                        expected=item.get('expected')
                        if expected and (source.stat().st_size,before)!=(expected['bytes'],expected['sha256']):raise ValueError('File changed since working sample')
                        target.parent.mkdir(exist_ok=True)
                        with source.open('rb') as src,target.open('xb') as dst:
                            for block in iter(lambda:src.read(1024*1024),b''): dst.write(block)
                        no_reparse(source)
                        if digest(target)!=before or digest(source)!=before: raise ValueError('File changed during export')
                        result.update(target=target.relative_to(out).as_posix(),bytes=target.stat().st_size,sha256=before)
                result['status']='exported'
            except (OSError,ValueError) as error: result.update(status='failed',error=str(error))
        results.append(result)
    artifacts=[]
    for view,entries in keys.items():
        if entries:
            snapshot=dict(format='ntbox-registry-snapshot',version=1,view=view,keys=[entries[k] for k in sorted(entries)])
            target=out/f'registry-{view}.json'
            target.write_text(json.dumps(snapshot,ensure_ascii=True,indent=2)+'\n',encoding='utf-8')
            artifacts.append(dict(path=target.name,view=view,sha256=digest(target)))
            try:
                target=out/f'registry-{view}.reg'; target.write_bytes(write_reg(snapshot))
                artifacts.append(dict(path=target.name,view=view,sha256=digest(target)))
            except ValueError as error: results.append(dict(status='failed',error=str(error),view=view))
    # Revalidate evidence after reading host state. A stale plan cannot silently become a complete export.
    checked_inventory(inventory_path)
    if digest(inventory_path)!=inventory_hash or policy_path.read_bytes()!=policy_raw: raise ValueError('Inputs changed during export')
    if snapshot_source and digest(snapshot_path)!=snapshot_source['sha256']:raise ValueError('Saved registry snapshot changed during export')
    manifest=dict(version=1,status='partial' if any(r['status']=='failed' for r in results) else 'complete',
        snapshot_time='saved-registry-snapshot-time' if snapshot_source else 'export-time-not-capture-time',started_utc=started,finished_utc=datetime.now(timezone.utc).isoformat(),
        inventory_sha256=inventory_hash,policy_sha256=hashlib.sha256(policy_raw).hexdigest(),
        registry_artifacts=artifacts,results=results)
    if snapshot_source:manifest['registry_snapshot']=snapshot_source
    (out/'inventory.json').write_bytes(inventory_path.read_bytes()); (out/'selection.json').write_bytes(policy_raw)
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=True,indent=2)+'\n',encoding='utf-8')
    if manifest['status']=='complete': (out/'INCOMPLETE').unlink()
    return manifest
