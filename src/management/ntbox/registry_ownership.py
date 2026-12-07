"""Offline ownership of COM metadata whose files are mapped into the payload."""
import hashlib
import json
import re
from ntbox.native_profile import parse_snapshot
from ntbox.paths import classify

CLASS_KEY = re.compile(r'^(HKEY_CLASSES_ROOT|HKEY_(?:LOCAL_MACHINE|CURRENT_USER)\\Software\\Classes)'
                       r'\\(Wow6432Node\\)?(CLSID|TypeLib|Interface)\\(\{[0-9a-f-]{36}\})(?:\\(.*))?$', re.I)


def resolve(bundle, view):
    explicit = list(bundle['config']['registry']['owned_keys'])
    if not bundle['config']['registry'].get('com_metadata', False):
        return explicit, None
    raw = bundle['paths']['snapshot'].read_bytes()
    policy_raw = bundle['paths']['path_rules'].read_bytes()
    policy = json.loads(policy_raw)
    if policy.get('version') != 1: raise ValueError('Unsupported path policy version')
    root, payload = bundle['root'], bundle['paths']['payload']
    available = {}
    for path in payload.rglob('*'):
        if path.is_symlink() or getattr(path.stat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked payload resources are not supported')
        if not path.resolve().is_relative_to(payload.resolve()): raise ValueError('Payload resource escapes payload')
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            if relative.casefold() in available: raise ValueError('Ambiguous payload path')
            available[relative.casefold()] = relative
    keys = parse_snapshot(raw)['keys']
    chosen = {}; identities = set(); candidates = []
    for key in keys:
        match = CLASS_KEY.fullmatch(key['path'])
        if not match: continue
        if match[2] and view != 32: continue
        prefix, _, kind, guid, tail = match.groups()
        root_key = key['path'][:len(key['path'])-len(tail)-1] if tail else key['path']
        candidates.append((key, match, root_key))
        if not (kind.casefold() == 'typelib' and tail and tail.rsplit('\\',1)[-1].casefold() == ('win32' if view==32 else 'win64')):
            continue
        for value in key['values']:
            if value['name'] or value['type'] not in (1,2): continue
            try:
                original = bytes.fromhex(value['data_hex']).decode('utf-16-le').rstrip('\0')
                mapped = classify(original, policy, available)
            except (ValueError, UnicodeError): continue
            if mapped['status'] != 'mapped': continue
            chosen[root_key.casefold()] = dict(root=root_key, key=key['path'], original=original,
                relative=mapped['binding']['relative'], reason='local-typelib-file')
            identities.add(guid.casefold())
    # Interfaces can require their TypeLib even when activation is handled locally.
    for key, match, root_key in candidates:
        if match[3].casefold()!='interface' or (match[5] or '').casefold()!='typelib': continue
        for value in key['values']:
            if value['name'] or value['type'] not in (1,2): continue
            try: guid=bytes.fromhex(value['data_hex']).decode('utf-16-le').rstrip('\0')
            except (ValueError, UnicodeError): continue
            if guid.casefold() in identities:
                chosen[root_key.casefold()]=dict(root=root_key,key=key['path'],typelib=guid,reason='interface-of-local-typelib')
    # Routing aliases do not merge physical hives or copy their values into HKCR.
    routing = {key.casefold():key for key in explicit}
    for item in chosen.values():
        path=item['root'];routing[path.casefold()]=path
        match=CLASS_KEY.fullmatch(path)
        if match and match[1].casefold()!='hkey_classes_root':
            alias='HKEY_CLASSES_ROOT\\'+('Wow6432Node\\' if match[2] else '')+match[3]+'\\'+match[4]
            routing[alias.casefold()]=alias
    # Keep the explicit, frequently used application roots first in the matcher.
    explicit_folded={key.casefold() for key in explicit}
    resolved=explicit+[routing[key] for key in sorted(routing) if key not in explicit_folded]
    return resolved, dict(format='ntbox-registry-ownership',version=1,view=view,
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),path_policy_sha256=hashlib.sha256(policy_raw).hexdigest(),
        evidence=[chosen[k] for k in sorted(chosen)],explicit_roots=explicit,resolved_roots=resolved,
        physical_hives_preserved=True,HKCR_merge_performed=False)
