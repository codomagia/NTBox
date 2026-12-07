"""Lossless read-only snapshots of explicitly selected physical registry subtrees."""
from datetime import datetime, timezone
import ctypes as c
import ctypes.wintypes as w
import hashlib
import json
import time


HIVES = ('HKEY_LOCAL_MACHINE', 'HKEY_CURRENT_USER', 'HKEY_USERS')


def physical_path(hive, subkey):
    return hive + ('\\' + subkey.rstrip('\\') if subkey else '')


def read_tree(hive, subkey, view, progress=None):
    import winreg
    if hive not in HIVES or view not in (32,64):
        raise ValueError('Physical hive and explicit view required')
    api=c.WinDLL('advapi32',use_last_error=True)
    api.RegEnumValueW.argtypes=[w.HKEY,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD),c.c_void_p,
                               c.POINTER(w.DWORD),c.c_void_p,c.POINTER(w.DWORD)]
    api.RegEnumValueW.restype=w.LONG
    flag=winreg.KEY_WOW64_32KEY if view==32 else winreg.KEY_WOW64_64KEY
    keys=[];issues=[];pending=[subkey]
    name=c.create_unicode_buffer(32768)
    capacity=16384;data=c.create_string_buffer(capacity)
    checkpoint=time.perf_counter()
    while pending:
        path=pending.pop()
        try:
            with winreg.OpenKey(getattr(winreg,hive),path,0,winreg.KEY_READ|flag) as handle:
                children,count,_=winreg.QueryInfoKey(handle)
                values=[]
                for index in range(count):
                    while True:
                        chars=w.DWORD(len(name));kind=w.DWORD();size=w.DWORD(capacity)
                        status=api.RegEnumValueW(int(handle),index,name,c.byref(chars),None,c.byref(kind),data,c.byref(size))
                        if status==234 and capacity<64*1024*1024:
                            wanted=max(capacity*2,size.value)
                            if wanted>64*1024*1024:raise ValueError('Registry value exceeds snapshot capacity')
                            capacity=wanted
                            data=c.create_string_buffer(capacity)
                            continue
                        if status:raise OSError(status,'RegEnumValueW snapshot failed')
                        values.append(dict(name=name.value,type=kind.value,data_hex=c.string_at(data,size.value).hex()))
                        break
                pending.extend((path+'\\' if path else '')+winreg.EnumKey(handle,i) for i in range(children))
                keys.append(dict(path=physical_path(hive,path),values=sorted(values,key=lambda v:v['name'].casefold())))
                if progress is not None and time.perf_counter()-checkpoint>=1:
                    progress(dict(hive=hive,view=view,keys=len(keys),path=physical_path(hive,path)))
                    checkpoint=time.perf_counter()
        except (OSError,ValueError) as exc:
            code=getattr(exc,'winerror',None) or getattr(exc,'errno',None)
            if path==subkey and code in (2,3):continue
            issues.append(dict(path=physical_path(hive,path),code=code,error=str(exc)))
    return sorted(keys,key=lambda k:k['path'].casefold()),issues


def capture(scopes, label, reader=read_tree, progress=None):
    seen=set();records=[];issues=[]
    for scope in scopes:
        hive,subkey,view=scope['hive'],scope['subkey'],scope['view']
        if hive not in HIVES or not isinstance(subkey,str) or type(view) is not int or view not in (32,64):
            raise ValueError('Explicit physical subtree/view required')
        identity=hive,subkey.casefold().rstrip('\\'),view
        if identity in seen:raise ValueError('Duplicate registry scope')
        seen.add(identity)
        if progress is not None:
            progress(dict(hive=hive,view=view,keys=0,path=physical_path(hive,subkey)))
        keys,errors=reader(hive,subkey,view,progress=progress) if reader is read_tree and progress is not None else reader(hive,subkey,view)
        records.append(dict(scope=scope,keys=keys))
        issues.extend(dict(view=view,**e) for e in errors)
    return dict(format='ntbox-physical-registry-snapshot',version=1,label=label,
                taken_utc=datetime.now(timezone.utc).isoformat(),roots=records,issues=issues,
                complete=not issues,cleanliness='not-inferred',acl_captured=False,
                consistency='sequential-not-atomic')


def index(snapshot):
    if not isinstance(snapshot,dict) or snapshot.get('format')!='ntbox-physical-registry-snapshot' or type(snapshot.get('version')) is not int or snapshot['version']!=1:
        raise ValueError('Expected physical registry snapshot version 1')
    if type(snapshot.get('complete')) is not bool or not isinstance(snapshot.get('roots'),list):
        raise ValueError('Invalid snapshot completeness or roots')
    keys={};values={}
    for record in snapshot['roots']:
        scope=record['scope'];prefix=physical_path(scope['hive'],scope['subkey'])
        view=scope['view']
        if scope['hive'] not in HIVES or type(view) is not int or view not in (32,64) or not isinstance(scope['subkey'],str):
            raise ValueError('Explicit physical subtree/view required')
        for key in record['keys']:
            path=key['path'];folded=path.casefold()
            if folded!=prefix.casefold() and not folded.startswith(prefix.casefold()+'\\'):
                raise ValueError('Key outside snapshot scope')
            identity=view,folded
            if identity in keys:raise ValueError('Overlapping snapshot scopes')
            keys[identity]=path
            for value in key['values']:
                if not isinstance(value.get('name'),str) or type(value.get('type')) is not int or not 0<=value['type']<=0xffffffff or not isinstance(value.get('data_hex'),str):
                    raise ValueError('Invalid registry name/type/bytes')
                try:bytes.fromhex(value['data_hex'])
                except ValueError:raise ValueError('Invalid registry raw bytes') from None
                identity=view,folded,value['name'].casefold()
                if identity in values:raise ValueError('Duplicate registry value')
                values[identity]=dict(key=path,view=view,**value)
    return keys,values


def difference(before,after):
    if [r['scope'] for r in before['roots']]!=[r['scope'] for r in after['roots']]:
        raise ValueError('Snapshot scopes differ')
    old_keys,old=index(before);new_keys,new=index(after)
    changes=[]
    for identity in sorted(old.keys()|new.keys()):
        left,right=old.get(identity),new.get(identity)
        signature=lambda v:None if v is None else (v['type'],v['data_hex'])
        if signature(left)!=signature(right):
            changes.append(dict(action='added' if left is None else 'removed' if right is None else 'changed',
                                before=left,after=right))
    return dict(format='ntbox-registry-difference',version=1,
                before_label=before['label'],after_label=after['label'],
                complete=before['complete'] and after['complete'],
                added_keys=[dict(view=k[0],key=new_keys[k]) for k in sorted(new_keys.keys()-old_keys.keys())],
                removed_keys=[dict(view=k[0],key=old_keys[k]) for k in sorted(old_keys.keys()-new_keys.keys())],
                values=changes)


class UncoveredRegistryResource(ValueError):
    pass


class SnapshotRegistry:
    """Read raw values from a complete saved scope; no host fallback."""
    def __init__(self,snapshot):
        if snapshot.get('complete') is not True or not isinstance(snapshot.get('issues'),list) or snapshot['issues']:
            raise ValueError('Complete physical registry snapshot required')
        self.keys,self.values=index(snapshot)
        self.scopes=[(r['scope']['view'],physical_path(r['scope']['hive'],r['scope']['subkey']).casefold()) for r in snapshot['roots']]

    def read(self,key,view,name):
        folded=key.casefold()
        if not any(v==view and (folded==prefix or folded.startswith(prefix+'\\')) for v,prefix in self.scopes):
            raise UncoveredRegistryResource('Resource is outside saved registry scopes')
        if (view,folded) not in self.keys:raise OSError(2,'Key absent within saved scope')
        if name is None:return None
        value=self.values.get((view,folded,name.casefold()))
        if value is None:raise OSError(2,'Value absent within saved scope')
        return value['type'],bytes.fromhex(value['data_hex'])


def save(path,report):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,ensure_ascii=True,separators=(',',':'));stream.write('\n')
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def extract_view(snapshot,view,before=None):
    """Offline export of one explicit view; keep physical hives and complete values.

    With a baseline, select newly added or changed keys, keeping every current
    value in each selected key. Deletions stay in the delta, never become imports.
    """
    if type(view) is not int or view not in (32,64):raise ValueError('Explicit 32/64 view required')
    index(snapshot)
    if not snapshot['complete'] or before is not None and not before['complete']:
        raise ValueError('Incomplete snapshot cannot be exported as complete resources')
    selected=None
    if before is not None:
        delta=difference(before,snapshot)
        selected={(k['view'],k['key'].casefold()) for k in delta['added_keys']}
        selected.update((v['after']['view'],v['after']['key'].casefold()) for v in delta['values'] if v['after'] is not None)
    keys=[key for record in snapshot['roots'] if record['scope']['view']==view for key in record['keys']
          if selected is None or (view,key['path'].casefold()) in selected]
    return dict(format='ntbox-registry-snapshot',version=1,view=view,keys=sorted(keys,key=lambda k:k['path'].casefold()),
                physical_hives_preserved=True,selection='new-or-changed-keys' if before else 'complete-selected-view',
                source_label=snapshot['label'])


def project_subtrees(snapshot,scopes):
    """Select many subtrees in one pass, without repeatedly scanning the full hive."""
    index(snapshot)
    selected={};order=[]
    for scope in scopes:
        if scope['hive'] not in HIVES or scope['view'] not in (32,64) or not isinstance(scope['subkey'],str):
            raise ValueError('Explicit physical subtree/view required')
        identity=(scope['view'],physical_path(scope['hive'],scope['subkey']).casefold())
        if identity in selected:raise ValueError('Duplicate projection scope')
        selected[identity]=dict(scope=dict(scope),keys=[]);order.append(identity)
    for record in snapshot['roots']:
        view=record['scope']['view']
        for key in record['keys']:
            parts=key['path'].casefold().split('\\')
            ancestor=parts[0]
            target=selected.get((view,ancestor))
            if target is not None:target['keys'].append(key)
            for part in parts[1:]:
                ancestor+='\\'+part
                target=selected.get((view,ancestor))
                if target is not None:target['keys'].append(key)
    result=dict(snapshot,roots=[selected[k] for k in order],projection=True)
    index(result)  # Overlapping selected scopes must not silently duplicate keys.
    return result
