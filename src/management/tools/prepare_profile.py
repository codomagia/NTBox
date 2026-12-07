"""Copy existing extracted resources; never execute or register them."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.registry import decode_reg, parse_reg
from ntbox.workspace import require_external


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def prepare(source, registry, root, directories=None, executable=None):
    root=require_external(root)
    source, registry = source.resolve(), registry.resolve()
    assets = root / 'assets'
    if assets.exists():
        raise ValueError('assets already exists; use --verify instead of overwriting')
    snapshot = parse_reg(decode_reg(registry.read_bytes()))
    directories = list(directories) if directories is not None else [p.name for p in source.iterdir() if p.is_dir()]
    if not directories:
        raise ValueError('Select at least one source directory')
    for name in directories:
        if Path(name).name != name or name in ('.', '..') or ':' in name:
            raise ValueError('Source directory must be a single relative name')
        if not (source / name).is_dir():
            raise ValueError(f'Missing source directory: {name}')
    if executable and not (source / executable).is_file():
        raise ValueError('Missing requested executable')
    records = []
    # A failed copy deliberately remains visible as an incomplete assets directory.
    # No existing resources are deleted automatically.
    for name in directories:
        for src in sorted((source / name).rglob('*')):
            if src.is_symlink() or src.stat().st_file_attributes & 0x400:
                raise ValueError(f'Reparse point in source: {src}')
            relative = src.relative_to(source)
            target = assets / 'payload' / relative
            if src.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif src.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                before = digest(src)
                shutil.copy2(src, target)
                if digest(target) != before or digest(src) != before:
                    raise ValueError(f'Source changed or copy mismatch: {src}')
                records.append({'path': target.relative_to(assets).as_posix(),
                                'size': target.stat().st_size, 'sha256': before})
    target_reg = assets / 'registry/source.reg'
    target_reg.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(registry, target_reg)
    if parse_reg(decode_reg(target_reg.read_bytes())) != snapshot:
        raise ValueError('Registry changed during import')
    records.append({'path': 'registry/source.reg', 'size': target_reg.stat().st_size,
                    'sha256': digest(target_reg)})
    write_json(root / 'build/registry.json', snapshot)
    manifest = {
        'version': 1,
        'registry_snapshot': 'registry/source.reg',
        'sources': {'extracted_files': str(source), 'registry': str(registry)},
        'limitations': [
            'Existing resource directories; original distribution identity not verified.',
            'Provided registry snapshot; completeness and host independence not verified.',
            'No automatic COM ownership selection; snapshot is not active runtime policy.'
        ],
        'registry_keys': len(snapshot['keys']),
        'registry_values': sum(len(k['values']) for k in snapshot['keys']),
        'files': records,
    }
    write_json(assets / 'manifest.json', manifest)
    return manifest


def verify(root):
    assets = root / 'assets'
    manifest = json.loads((assets / 'manifest.json').read_text(encoding='utf-8'))
    expected = set()
    for item in manifest['files']:
        path = (assets / item['path']).resolve()
        if not path.is_relative_to(assets.resolve()):
            raise ValueError('Manifest path escapes assets')
        expected.add(item['path'])
        if not path.is_file() or path.stat().st_size != item['size'] or digest(path) != item['sha256']:
            raise ValueError(f'Integrity mismatch: {item["path"]}')
    actual = {p.relative_to(assets).as_posix() for p in assets.rglob('*') if p.is_file()}
    if actual != expected | {'manifest.json'}:
        raise ValueError('Untracked or missing asset files')
    # Older imported manifests used this fixed name; keep them verifiable.
    registry_relative = manifest.get('registry_snapshot', 'registry/turbo.reg')
    if not isinstance(registry_relative, str) or registry_relative not in expected:
        raise ValueError('Registry snapshot is not listed in the manifest')
    snapshot = parse_reg(decode_reg((assets / registry_relative).read_bytes()))
    generated = json.loads((root / 'build/registry.json').read_text(encoding='utf-8'))
    if snapshot != generated:
        raise ValueError('Derived registry profile differs from source')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-files', type=Path)
    parser.add_argument('--source-registry', type=Path)
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--root', type=Path, required=True, help='External laboratory source folder; never the development repository')
    parser.add_argument('--directory', action='append', help='Source directory to copy; repeat for multiple directories')
    args = parser.parse_args()
    if args.verify:
        result = verify(args.root)
    elif args.source_files and args.source_registry:
        result = prepare(args.source_files, args.source_registry, args.root, args.directory)
    else:
        parser.error('Provide both sources or --verify')
    print(json.dumps({'files': len(result['files']), 'registry_keys': result['registry_keys'],
                      'registry_values': result['registry_values'], 'status': 'verified' if args.verify else 'prepared'}))
