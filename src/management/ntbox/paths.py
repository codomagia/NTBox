"""Offline path bindings. Never rewrite the immutable registry snapshot."""
import ntpath
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urlsplit

PATH_MARKER = re.compile(r'[a-z]:[\\/]|file:/|%[^%]+%|\\\\', re.I)


def relative_path(path):
    path = path.replace('\\', '/')
    if not path or path.startswith('/') or ':' in path or '..' in path.split('/'):
        raise ValueError('Expected safe portable-relative path')
    return str(PurePosixPath(path))


def materialize(binding, portable_root):
    """Reference resolver; native runtime must implement the same contract."""
    if not ntpath.isabs(portable_root) or not ntpath.splitdrive(portable_root)[0]:
        raise ValueError('Expected absolute Windows portable root')
    target = relative_path(binding['relative'])
    resolved = ntpath.join(portable_root, target.replace('/', '\\'))
    if binding.get('before')=='file:///' and not binding.get('after'):
        if not re.fullmatch(r'[A-Za-z]:',ntpath.splitdrive(portable_root)[0]):
            raise ValueError('File URI bindings require a drive-letter bundle root')
        return 'file:///'+quote(resolved.replace('\\','/'),safe='/:')
    return binding.get('before', '') + resolved + binding.get('after', '')


def split_path(text):
    if text.startswith('"'):
        end = text.find('"', 1)
        if end < 0:
            return None
        return '"', text[1:end], text[end:]
    # Resource references and common executable command lines have meaningful tails.
    match = re.fullmatch(r'(.+?\.(?:dll|ocx|exe|tlb))((?:\s*,\s*-?\d+)|(?:\s+.*))', text, re.I)
    if match:
        return '', match[1], match[2]
    return '', text, ''


def classify(text, policy, available):
    if text.lower().startswith('file:'):
        try:
            uri=urlsplit(text)
            path=unquote(uri.path,errors='strict')
            if uri.netloc or uri.query or uri.fragment or any(c in text for c in '\r\n\0') or not re.match(r'^/[a-z]:/',path,re.I):
                raise ValueError('Unsupported file URI')
            result=classify(path[1:],policy,available)
            if result['status']=='mapped':
                if result['binding']['before'] or result['binding']['after']:
                    raise ValueError('File URI must contain a plain path')
                result['binding']['before']='file:///'
            return result
        except (ValueError,UnicodeError):
            return {'status':'review','reason':'unsupported-file-uri'}
    parts = split_path(text)
    if parts is None or '\0' in text:
        return {'status': 'review', 'reason': 'unsupported-path-syntax'}
    before, path, after = parts
    path = path.replace('/', '\\')
    if '..' in path.split('\\'):
        return {'status': 'review', 'reason': 'parent-traversal'}
    trailing = '\\' if path.endswith('\\') else ''
    normalized = path.rstrip('\\')
    for rule in sorted(policy['prefixes'], key=lambda r: -len(r['source'])):
        prefix = rule['source'].rstrip('\\')
        if normalized.casefold() == prefix.casefold() or normalized.casefold().startswith(prefix.casefold() + '\\'):
            suffix = normalized[len(prefix):].lstrip('\\')
            target = relative_path(rule['target'] + ('/' + suffix if suffix else ''))
            return bind_target(target, before, trailing + after, available)
    system = re.fullmatch(r'[a-z]:\\windows\\(syswow64|system32)(?:\\(.*))?', normalized, re.I)
    if system:
        name = (system[2] or '').casefold()
        if name in policy['system_components']:
            return bind_target(policy['system_components'][name], before, trailing + after, available)
        return {'status': 'host', 'reason': 'windows-component-review-ownership',
                'system_directory': system[1].lower()}
    return {'status': 'review', 'reason': 'no-explicit-rule'}


def bind_target(target, before, after, available):
    target = relative_path(target)
    actual = available.get(target.casefold())
    if actual is None:
        return {'status': 'missing', 'reason': 'target-not-in-payload', 'candidate': target}
    return {'status': 'mapped', 'binding': {'relative': actual, 'before': before, 'after': after}}


def adapt(snapshot, policy, root, payload=None):
    # Case-insensitive index matching Windows lookup. Directories are also resources.
    available = {}
    payload = payload or root / 'assets/payload'
    if not payload.resolve().is_relative_to(root.resolve()):
        raise ValueError('Payload resource escapes bundle')
    if payload.is_dir() and payload.resolve()!=root.resolve():
        relative=payload.relative_to(root).as_posix()
        available[relative.casefold()]=relative
    for path in payload.rglob('*'):
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Payload resource escapes bundle')
        if '.ntbox' in path.relative_to(root).parts:
            continue
        relative = path.relative_to(root).as_posix()
        folded = relative.casefold()
        if folded in available:
            raise ValueError('Ambiguous case-insensitive payload path')
        available[folded] = relative
    patches, findings = [], []
    state = {(r['key'].casefold(), r['name'].casefold()): r for r in policy['state_values']}
    history = {k.casefold() for k in policy['clear_history_keys']}
    for key in snapshot['keys']:
        for value in key['values']:
            identity = {'key': key['path'], 'name': value['name'], 'type': value['type']}
            if key['path'].casefold() in history and re.fullmatch(r'File\d+', value['name'], re.I):
                patches.append({**identity, 'action': 'delete-value', 'reason': 'recent-project-history'})
                continue
            special = state.get((key['path'].casefold(), value['name'].casefold()))
            if special:
                if value['type'] not in (1, 2):
                    raise ValueError('State path requires string registry type')
                patches.append({**identity, 'action': 'bind-path', 'binding': {
                    'relative': relative_path(special['target']), 'before': '', 'after': '\\'
                }, 'storage': 'state'})
                continue
            if value['type'] not in (1, 2, 7):
                continue
            try:
                text = bytes.fromhex(value['data_hex']).decode('utf-16-le').rstrip('\0')
            except UnicodeDecodeError:
                findings.append({**identity, 'status': 'review', 'reason': 'invalid-utf16'})
                continue
            if not PATH_MARKER.search(text):
                continue
            result = classify(text, policy, available)
            if value['type'] == 7:
                result = {'status': 'review', 'reason': 'multi-string-needs-element-bindings'}
            findings.append({**identity, 'original': text, **result})
            if result['status'] == 'mapped':
                patches.append({**identity, 'action': 'bind-path', 'binding': result['binding'], 'storage': 'payload'})
    return {'format': 'ntbox-path-overlay', 'version': 1, 'patches': patches}, findings
