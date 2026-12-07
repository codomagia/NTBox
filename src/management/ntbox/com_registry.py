"""Resolve local native COM activation from immutable registrations and path policy.

No host registry reads, registration calls, basename guessing or HKCR ownership.
Ambiguous and unsupported registrations remain visible in the report.
Managed discovery is separately opt-in and reads payload metadata only.
"""
import hashlib
import json
import re
import struct
import uuid
import subprocess
from ntbox.bundle import local
from ntbox.native_profile import parse_snapshot
from ntbox.paths import classify


SERVER_KEY = re.compile(
    r'^(HKEY_CLASSES_ROOT|HKEY_(?:LOCAL_MACHINE|CURRENT_USER)\\Software\\Classes)'
    r'\\(Wow6432Node\\)?CLSID\\(\{[0-9a-f-]+\})\\InprocServer32$', re.I)


def text(value):
    if value is None or value['type'] not in (1, 2):
        raise ValueError('Expected REG_SZ or REG_EXPAND_SZ')
    result = bytes.fromhex(value['data_hex']).decode('utf-16-le').rstrip('\0')
    if not result or '\0' in result:
        raise ValueError('Invalid registry string')
    return result


def native_machine(path):
    with path.open('rb') as stream:
        dos = stream.read(64)
        if len(dos) != 64 or dos[:2] != b'MZ':
            raise ValueError('Not a PE image')
        stream.seek(struct.unpack_from('<I', dos, 60)[0])
        pe = stream.read(24)
    if len(pe) != 24 or pe[:4] != b'PE\0\0' or not struct.unpack_from('<H', pe, 22)[0] & 0x2000:
        raise ValueError('Not a PE DLL')
    return struct.unpack_from('<H', pe, 4)[0]


def discover(bundle, arch):
    root, paths = bundle['root'], bundle['paths']
    raw = paths['snapshot'].read_bytes()
    policy_raw = paths['path_rules'].read_bytes()
    policy = json.loads(policy_raw)
    if policy.get('version') != 1: raise ValueError('Unsupported path policy version')
    available = {}
    for path in paths['payload'].rglob('*'):
        if '.ntbox' in path.relative_to(root).parts or any(path.is_relative_to(paths[k]) for k in ('state','logs')):
            continue
        if not path.resolve().is_relative_to(paths['payload'].resolve()):
            raise ValueError('Payload resource escapes payload')
        if path.is_symlink() or getattr(path.stat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked payload resources are not supported')
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name.casefold() in available: raise ValueError('Ambiguous payload path')
            available[name.casefold()] = name
    report = dict(format='ntbox-com-discovery', version=1, architecture=arch,
                  snapshot_sha256=hashlib.sha256(raw).hexdigest(),
                  path_policy_sha256=hashlib.sha256(policy_raw).hexdigest(),
                  registrations=[], conflicts=[], classes=[])
    candidates = {}; servers = {}
    from ntbox.managed_registry import Resolver
    managed_resolver = Resolver(bundle, arch, available) if bundle['config'].get('com', {}).get('managed_registry_discovery', False) else None
    for key in parse_snapshot(raw)['keys']:
        match = SERVER_KEY.fullmatch(key['path'])
        if not match: continue
        item = dict(key=key['path'], raw_values=key['values'])
        report['registrations'].append(item)
        try:
            clsid = '{' + str(uuid.UUID(match[3])).upper() + '}'
            item['clsid'] = clsid
            if match[2] and arch != 'x86':
                item.update(status='other-view'); continue
            values = {v['name'].casefold(): v for v in key['values']}
            server = text(values.get(''))
            item['original_server'] = server
            if any(name in values for name in ('assembly', 'class', 'runtimeversion')):
                if managed_resolver is None:
                    item.update(status='review', reason='managed-registration-needs-assembly-policy'); continue
                relative, managed = managed_resolver.resolve(values, text)
                threading = text(values.get('threadingmodel'))
                threading = {'apartment':'Apartment', 'free':'Free', 'both':'Both', 'neutral':'Neutral'}.get(threading.casefold())
                if threading is None: raise ValueError('Unsupported threading model')
                entry = dict(clsid=clsid, server=relative, threading_model=threading, managed=managed)
                item.update(status='candidate', entry=entry, server_sha256=managed_resolver.digest(relative))
                candidates.setdefault(clsid, []).append(item)
                continue
            mapped = classify(server, policy, available)
            if mapped['status'] != 'mapped':
                item.update(status=mapped['status'], reason=mapped['reason'])
                if 'candidate' in mapped: item['candidate'] = mapped['candidate']
                continue
            binding = mapped['binding']
            # InprocServer32 accepts a DLL path, not executable arguments/resources.
            if binding['before'] not in ('', '"') or binding['after'] != ('"' if binding['before'] else ''):
                item.update(status='review', reason='server-path-has-arguments'); continue
            relative = binding['relative']
            path = local(root, relative)
            if not path.is_relative_to(paths['payload']): raise ValueError('Server outside payload')
            if relative not in servers:
                machine = native_machine(path)
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                servers[relative] = machine, digest
            machine, digest = servers[relative]
            if machine != (0x14c if arch == 'x86' else 0x8664):
                item.update(status='other-architecture'); continue
            threading = text(values.get('threadingmodel'))
            threading = {'apartment':'Apartment', 'free':'Free', 'both':'Both', 'neutral':'Neutral'}.get(threading.casefold())
            if threading is None: raise ValueError('Unsupported threading model')
            entry = dict(clsid=clsid, server=relative, threading_model=threading)
            item['server_sha256'] = digest
            item.update(status='candidate', entry=entry)
            candidates.setdefault(clsid, []).append(item)
        except (ValueError, UnicodeError, OSError, struct.error, subprocess.SubprocessError) as exc:
            item.update(status='review', reason=str(exc))
    for clsid, items in sorted(candidates.items()):
        signatures = {json.dumps(i['entry'],sort_keys=True) for i in items}
        if len(signatures) != 1:
            report['conflicts'].append(dict(clsid=clsid, keys=[i['key'] for i in items]))
            for item in items: item.update(status='conflict', reason='conflicting-registrations')
            continue
        report['classes'].append(items[0]['entry'])
        for item in items: item['status'] = 'selected'
    from collections import Counter
    report['summary'] = dict(Counter(i['status'] for i in report['registrations']))
    if managed_resolver is not None: report['managed_discovery'] = managed_resolver.report
    return report


def resolve(bundle, arch):
    explicit = bundle['config'].get('com', {}).get('classes', [])
    if not bundle['config'].get('com', {}).get('registry_discovery', False):
        return explicit, None
    report = discover(bundle, arch)
    entries = {str(uuid.UUID(e['clsid'])): e for e in report['classes']}
    report['explicit_overrides'] = []
    for entry in explicit:
        key = str(uuid.UUID(entry['clsid']))
        if key in entries:
            report['explicit_overrides'].append(dict(discovered=entries[key], explicit=entry))
        entries[key] = entry
    result = [entries[key] for key in sorted(entries)]
    report['resolved_classes'] = result
    return result, report
