"""Compare saved registry sources and explicit COM rules without touching the host."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.com_registry import resolve, SERVER_KEY
from ntbox.native_profile import parse_snapshot


def audit(bundle, sources, arch='x86'):
    probe = deepcopy(bundle)
    manual = probe['config'].setdefault('com', {}).pop('classes', [])
    probe['config']['com'].update(registry_discovery=True, managed_registry_discovery=True)
    reference, _ = resolve(probe, arch)
    expected = {entry['clsid'].casefold(): entry for entry in reference}
    output = dict(format='ntbox-profile-source-audit', version=1, architecture=arch,
        reference_classes=len(reference), explicit_classes=manual, sources=[],
        fresh_host_capture_performed=False, host_modified=False)
    for label, path in sources:
        path = Path(path).resolve(); raw = path.read_bytes()
        probe['paths']['snapshot'] = path
        entries, report = resolve(probe, arch)
        present = {entry['clsid'].casefold(): entry for entry in entries}
        registered = {}
        for key in parse_snapshot(raw)['keys']:
            match = SERVER_KEY.fullmatch(key['path'])
            if match: registered.setdefault(match[3].casefold(), []).append(key['path'])
        source = dict(label=label, path=str(path), sha256=hashlib.sha256(raw).hexdigest(),
            classes=len(entries), managed_classes=sum('managed' in e for e in entries),
            missing_from_reference=[expected[k] for k in sorted(expected.keys()-present.keys())],
            explicit_class_audit=[], discovery_summary=report['summary'])
        for entry in manual:
            key = entry['clsid'].casefold()
            source['explicit_class_audit'].append(dict(clsid=entry['clsid'],
                registration_keys=registered.get(key, []), discovered_entry=present.get(key),
                diagnosis='prepared-automatically' if key in present else
                    'registration-present-but-not-prepared' if key in registered else 'not-in-this-source'))
        output['sources'].append(source)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('--source', action='append', required=True, help='label=path-to-saved-REG')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--arch', choices=('x86', 'x64'), default='x86')
    args = parser.parse_args()
    if args.output.exists(): parser.error('Expected a new report path')
    sources = []
    for value in args.source:
        label, separator, path = value.partition('=')
        if not separator or not label: parser.error('Expected source label=path')
        sources.append((label, path))
    report = audit(load(args.config), sources, args.arch)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps([dict(label=s['label'], classes=s['classes'], managed=s['managed_classes'],
        missing=len(s['missing_from_reference'])) for s in report['sources']]))
