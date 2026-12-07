"""Sample exact trace resources read-only, or compare two saved samples offline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.environment_sample import sample,compare


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    take=commands.add_parser('take')
    take.add_argument('--inventory',type=Path,required=True)
    take.add_argument('--label',required=True)
    take.add_argument('--output',type=Path,required=True)
    diff=commands.add_parser('compare')
    diff.add_argument('--baseline',type=Path,required=True)
    diff.add_argument('--working',type=Path,required=True)
    diff.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists(): parser.error('Refusing to overwrite an existing report')
    if args.command=='take':
        raw=args.inventory.read_bytes()
        report=sample(json.loads(raw),hashlib.sha256(raw).hexdigest(),args.label)
    else:
        report=compare(json.loads(args.baseline.read_bytes()),json.loads(args.working.read_bytes()))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,ensure_ascii=True,indent=2);stream.write('\n')
    print(json.dumps(report.get('summary',dict(resources=len(report['resources'])))))


if __name__=='__main__':main()
