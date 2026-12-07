"""Export application resources from saved full snapshots without a legacy REG."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.installation_resources import select
from ntbox.capture_export import write_reg
from ntbox.registry_snapshot import save


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--before',type=Path)
    parser.add_argument('--view',type=int,choices=(32,64),default=32)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Expected new output directory')
    raw=args.snapshot.read_bytes();baseline=args.before.read_bytes() if args.before else None
    bundle=load(args.config,check_files=False);policy_raw=bundle['paths']['path_rules'].read_bytes()
    selected,policy,report=select(json.loads(raw),bundle,json.loads(policy_raw),args.view,
        json.loads(baseline) if baseline else None)
    report.update(snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        before_sha256=hashlib.sha256(baseline).hexdigest() if baseline else None,
        input_policy_sha256=hashlib.sha256(policy_raw).hexdigest())
    encoded=write_reg(selected);report['registry_sha256']=hashlib.sha256(encoded).hexdigest()
    args.output.mkdir(parents=True)
    save(args.output/'registry.json',selected)
    (args.output/'registry.reg').write_bytes(encoded)
    report['path_policy_sha256']=save(args.output/'paths.json',policy)
    save(args.output/'selection.json',report)
    print(json.dumps(dict(keys=report['keys'],unchanged=report['unchanged_keys'],
        CLSIDs=report['selected_CLSIDs'],owned_roots=len(report['owned_roots']),
        additional_path_bindings=len(report['file_identity_bindings']),legacy_registry_used=False)))
