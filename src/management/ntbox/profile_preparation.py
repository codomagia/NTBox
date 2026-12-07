"""Build an independent candidate without carrying explicit COM overrides."""
from copy import deepcopy
import hashlib
import json
from ntbox.registry_ownership import resolve
from ntbox.com_registry import resolve as resolve_classes
from ntbox.bundle import local


def equivalent(bundle, first, second):
    def signature(entry):
        entry = deepcopy(entry)
        def digest(path):
            with local(bundle['root'], path).open('rb') as stream:
                return hashlib.file_digest(stream, 'sha256').hexdigest()
        entry['server'] = digest(entry['server'])
        if 'managed' in entry:
            managed = entry['managed']
            managed['dependencies'] = sorted(digest(path) for path in managed.get('dependencies', []))
        return entry
    return signature(first) == signature(second)


def dumps_config(data):
    """Emit the bundle's validated TOML subset, including arrays of tables."""
    lines = []
    def scalar(value):
        if isinstance(value, str): return json.dumps(value, ensure_ascii=False)
        if type(value) is bool: return 'true' if value else 'false'
        if type(value) is int: return str(value)
        if isinstance(value, list) and all(not isinstance(v, dict) for v in value):
            return '[' + ', '.join(scalar(v) for v in value) + ']'
        raise ValueError('Unsupported bundle TOML value')
    def table(obj, prefix='', header=None):
        if header: lines.extend(['', header])
        for key, value in obj.items():
            if not isinstance(value, dict) and not (isinstance(value, list) and value and isinstance(value[0], dict)):
                lines.append(key + ' = ' + scalar(value))
        for key, value in obj.items():
            name = prefix + '.' + key if prefix else key
            if isinstance(value, dict): table(value, name, '[' + name + ']')
            elif isinstance(value, list) and value and isinstance(value[0], dict):
                for item in value: table(item, name, '[[' + name + ']]')
    table(data)
    return '\n'.join(lines) + '\n'


def candidate(bundle, arch='x86'):
    data = deepcopy(bundle['config'])
    explicit = data.get('com', {}).get('classes', [])
    data.setdefault('com', {})['classes'] = []
    data['com']['registry_discovery'] = True
    data['com']['managed_registry_discovery'] = True
    probe = dict(bundle, config=deepcopy(data))
    classes, _ = resolve_classes(probe, arch)
    by_clsid = {entry['clsid'].casefold(): entry for entry in classes}
    for entry in explicit:
        found = by_clsid.get(entry['clsid'].casefold())
        if found is None or not equivalent(bundle, entry, found):
            raise ValueError('Cannot automatically reproduce explicit COM class: ' + entry['clsid'])
    probe['config']['registry']['owned_keys'] = []
    probe['config']['registry']['com_metadata'] = True
    discovered, _ = resolve(probe, 32 if arch == 'x86' else 64)
    automatic = {key.casefold() for key in discovered}
    removed = [key for key in data['registry']['owned_keys'] if key.casefold() in automatic]
    data['registry']['owned_keys'] = [key for key in data['registry']['owned_keys'] if key.casefold() not in automatic]
    data['registry']['com_metadata'] = True
    report = dict(format='ntbox-profile-candidate', version=1,
        source_config_sha256=hashlib.sha256((bundle['root'] / 'ntbox.toml').read_bytes()).hexdigest(),
        registry_sha256=hashlib.sha256(bundle['paths']['snapshot'].read_bytes()).hexdigest(),
        path_policy_sha256=hashlib.sha256(bundle['paths']['path_rules'].read_bytes()).hexdigest(),
        removed_explicit_classes=explicit, removed_redundant_owned_roots=removed,
        automatic_classes=len(classes), explicit_classes_verified=True,
        retained_owned_roots=data['registry']['owned_keys'], retained_redirects=data.get('redirects', []),
        registry_data_recaptured=False, source_registry_retained=True,
        all_policy_automatic=False,
        limitations=['Registry bytes and path/ownership policy are retained from the reference.',
                     'Managed COM and dependency selection are automatic; this is not a clean-install recapture.'])
    return data, report
