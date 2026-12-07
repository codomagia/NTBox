"""Read selected physical registry subtrees, or compare two snapshots offline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.registry_snapshot import capture,difference,save


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    take=commands.add_parser('take')
    take.add_argument('--scopes',type=Path,required=True)
    take.add_argument('--label',required=True)
    take.add_argument('--output',type=Path,required=True)
    diff=commands.add_parser('compare')
    diff.add_argument('--before',type=Path,required=True)
    diff.add_argument('--after',type=Path,required=True)
    diff.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Refusing to overwrite existing snapshot')
    if args.command=='take':
        raw=args.scopes.read_bytes();report=capture(json.loads(raw),args.label)
        report['scopes_sha256']=hashlib.sha256(raw).hexdigest()
    else:
        before,after=args.before.read_bytes(),args.after.read_bytes()
        report=difference(json.loads(before),json.loads(after))
        report.update(before_sha256=hashlib.sha256(before).hexdigest(),after_sha256=hashlib.sha256(after).hexdigest())
    print(json.dumps(dict(sha256=save(args.output,report),complete=report['complete'])))


if __name__=='__main__':main()
