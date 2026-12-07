"""Create a fresh-state candidate using discovered COM, preserving the reference."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.profile_preparation import candidate
from tools.package_manual import create


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--arch', choices=('x86', 'x64'), default='x86')
    parser.add_argument('--project', type=Path)
    parser.add_argument('--allow-unresolved-paths', action='store_true')
    args = parser.parse_args()
    bundle = load(args.config)
    configuration, report = candidate(bundle, args.arch)
    result = create(args.config, args.destination, arch=args.arch, project=args.project,
        allow_unresolved_paths=args.allow_unresolved_paths, configuration=configuration)
    path = args.destination / '.ntbox/reports/profile-preparation.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(destination=str(args.destination.resolve()), files=len(result['files']),
        removed_explicit_classes=len(report['removed_explicit_classes']),
        removed_redundant_owned_roots=len(report['removed_redundant_owned_roots']),
        all_policy_automatic=report['all_policy_automatic'])))
