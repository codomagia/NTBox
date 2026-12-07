"""Export one physical view from a saved registry snapshot; never reads the host."""
import argparse,hashlib,json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.registry_snapshot import extract_view,save
from ntbox.capture_export import write_reg


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--before',type=Path)
    parser.add_argument('--view',type=int,choices=(32,64),required=True)
    parser.add_argument('--output',type=Path,required=True,help='New JSON; a REG sidecar is also written')
    args=parser.parse_args();reg=args.output.with_suffix('.reg')
    if args.output.suffix.lower()!='.json' or args.output.exists() or reg.exists():parser.error('Expected new JSON and REG paths')
    raw=args.snapshot.read_bytes();baseline=args.before.read_bytes() if args.before else None
    report=extract_view(json.loads(raw),args.view,json.loads(baseline) if baseline else None)
    report.update(snapshot_sha256=hashlib.sha256(raw).hexdigest(),before_sha256=hashlib.sha256(baseline).hexdigest() if baseline else None,
                  reg_import_requires_view=args.view)
    encoded=write_reg(report)
    save(args.output,report)
    with reg.open('xb') as stream:stream.write(encoded)
    print(json.dumps(dict(keys=len(report['keys']),values=sum(len(k['values']) for k in report['keys']),view=args.view)))


if __name__=='__main__':main()
