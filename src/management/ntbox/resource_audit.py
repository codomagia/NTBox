"""Read-only comparison of complete payload trees, including ignored files."""
import hashlib
from pathlib import Path


def inventory(root, directories=None):
    root = Path(root).resolve()
    result = {}
    starts = [root / name for name in directories] if directories else [root]
    for start in starts:
        if not start.resolve().is_relative_to(root) or not start.is_dir():
            raise ValueError('Expected an existing directory inside the audited root')
        for path in sorted([start, *start.rglob('*')]):
            if path.is_symlink() or getattr(path.stat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError(f'Reparse point in audit: {path}')
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            folded = relative.casefold()
            if folded in result:
                raise ValueError('Duplicate or ambiguous case-insensitive audit path')
            before = path.stat()
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError(f'File changed during audit: {path}')
            result[folded] = dict(path=relative, bytes=after.st_size, sha256=digest)
    return result


def compare(reference, payload):
    groups = dict(identical=[], different=[], reference_only=[], payload_only=[])
    for key in sorted(reference.keys() | payload.keys()):
        left, right = reference.get(key), payload.get(key)
        if left is None:
            groups['payload_only'].append(right)
        elif right is None:
            groups['reference_only'].append(left)
        elif (left['bytes'], left['sha256']) == (right['bytes'], right['sha256']):
            groups['identical'].append(left)
        else:
            groups['different'].append(dict(path=left['path'], reference=left, payload=right))
    return dict(format='ntbox-payload-audit', version=1,
                summary={k: len(v) for k, v in groups.items()}, **groups)
