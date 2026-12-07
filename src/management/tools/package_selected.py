"""Package a selected physical installation snapshot, with no legacy REG input."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from tools.package_manual import create


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('selection',type=Path)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--project',type=Path)
    parser.add_argument('--allow-unresolved-paths',action='store_true')
    args=parser.parse_args()
    report=json.loads((args.selection/'selection.json').read_bytes())
    if report.get('format')!='ntbox-installation-selection' or report.get('legacy_registry_used') is not False:
        parser.error('Expected a selected installation without a legacy REG')
    if hashlib.sha256((args.selection/'registry.reg').read_bytes()).hexdigest()!=report['registry_sha256']:
        parser.error('Selected registry hash mismatch')
    if hashlib.sha256((args.selection/'paths.json').read_bytes()).hexdigest()!=report['path_policy_sha256']:
        parser.error('Selected path policy hash mismatch')
    data=deepcopy(load(args.config,check_files=False)['config'])
    data['registry'].update(snapshot='.ntbox/registry/installed.reg',path_rules='.ntbox/registry/paths.json',
        owned_keys=report['owned_roots'],com_metadata=True)
    data['com']=dict(registry_discovery=True,managed_registry_discovery=True,classes=[])
    result=create(args.config,args.destination,arch='x86' if report['view']==32 else 'x64',project=args.project,
        allow_unresolved_paths=args.allow_unresolved_paths,configuration=data,
        resource_overrides=dict(snapshot=args.selection/'registry.reg',path_rules=args.selection/'paths.json'))
    provenance=args.destination/'.ntbox/reports/installation-selection.json'
    provenance.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(destination=str(args.destination.resolve()),files=len(result['files']),
        registry_keys=report['keys'],unchanged_keys=report['unchanged_keys'],legacy_registry_used=False)))
