"""Compile explicitly owned registry subtrees to the native portable snapshot."""
import hashlib
import json
from pathlib import Path
import struct
import zlib
from ntbox.paths import adapt, relative_path
from ntbox.registry import decode_reg, parse_reg


def parse_snapshot(raw):
    text=decode_reg(raw)
    meaningful=[line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(';')]
    return {'keys':[]} if meaningful==['Windows Registry Editor Version 5.00'] else parse_reg(text)


def identity(config,registry,policy,view):
    digest=hashlib.sha256(b'NTBox-native-profile-v1\0'+struct.pack('<I',view))
    for raw in (config,registry,policy):
        digest.update(struct.pack('<Q',len(raw))); digest.update(raw)
    return digest.hexdigest()


def utf16(text):
    if '\0' in text: raise ValueError('Embedded NUL in native string')
    return (text+'\0').encode('utf-16-le')


def compile_base(bundle,profile_hash,view,*,allow_unresolved_paths=False,owned_keys=None):
    paths,config,root=bundle['paths'],bundle['config'],bundle['root']
    snapshot=parse_snapshot(paths['snapshot'].read_bytes())
    if owned_keys is None:
        from ntbox.registry_ownership import resolve
        owned_keys,_=resolve(bundle,view)
    roots={key.rstrip('\\').casefold() for key in owned_keys}
    def selected_key(key):
        path=key['path'].casefold()
        while path:
            if path in roots:return True
            path=path.rpartition('\\')[0]
        return False
    selected={'keys':[key for key in snapshot['keys'] if selected_key(key)]}
    policy=json.loads(paths['path_rules'].read_text(encoding='utf-8'))
    if policy.get('version')!=1: raise ValueError('Unsupported path policy version')
    overlay,findings=adapt(selected,policy,root,paths['payload'])
    unresolved=[f for f in findings if f['status']!='mapped']
    if unresolved and not allow_unresolved_paths:
        samples='; '.join(f.get('original',f.get('reason','unknown')) for f in unresolved[:3])
        raise ValueError(f'Owned profile has {len(unresolved)} unresolved path values: {samples}')
    patches={(p['key'].casefold(),p['name'].casefold()):p for p in overlay['patches']}
    payload=bytearray(); values=0; bindings=0; directories=set()
    for key in selected['keys']:
        path=utf16(key['path'])
        if len(path)>1024: raise ValueError('Registry key exceeds runtime IPC capacity')
        payload.extend(struct.pack('<6I',0,view,len(path)//2,0,0,0)); payload.extend(path)
        for value in key['values']:
            patch=patches.get((key['path'].casefold(),value['name'].casefold()))
            if patch and patch['action']=='delete-value': continue
            name=utf16(value['name'])
            if len(name)>256: raise ValueError('Registry value name exceeds runtime IPC capacity')
            kind=1; data=bytes.fromhex(value['data_hex'])
            if patch:
                if patch['action']!='bind-path' or value['type'] not in (1,2): raise ValueError('Unsupported native patch')
                b=patch['binding']; relative=relative_path(b['relative'])
                parts=[utf16(relative),utf16(b.get('before','')),utf16(b.get('after',''))]
                data=struct.pack('<3I',*(len(p)//2 for p in parts))+b''.join(parts)
                kind=2; bindings+=1
                if patch.get('storage')=='state':
                    target=(root/relative).resolve()
                    if not target.is_relative_to(paths['state']): raise ValueError('State binding must stay inside configured state')
                    directories.add(target.relative_to(root).as_posix())
            elif len(data)>4096:
                raise ValueError('Registry value exceeds runtime IPC capacity')
            payload.extend(struct.pack('<6I',kind,view,len(path)//2,len(name)//2,value['type'],len(data)))
            payload.extend(path); payload.extend(name); payload.extend(data); values+=1
    if len(payload)>128*1024*1024: raise ValueError('Profile exceeds native file capacity')
    header=b'NBS1'+bytes.fromhex(profile_hash)+struct.pack('<3I',len(payload),zlib.crc32(payload),0)
    return header+payload,{'keys':len(selected['keys']),'values':values,'bindings':bindings,
        'directories':sorted(directories),'unresolved_paths':unresolved,
        'unresolved_action':'preserve-original' if allow_unresolved_paths else 'reject'}
