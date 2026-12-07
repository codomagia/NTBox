"""Build a new derived REG; keep immutable sources and report every overridden value."""
import argparse,hashlib,json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.native_profile import parse_snapshot
from ntbox.registry_merge import merge
from ntbox.capture_export import write_reg


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',type=Path,required=True)
    parser.add_argument('--captured',type=Path,required=True)
    parser.add_argument('--view',type=int,choices=(32,64),required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--prefer-captured-classes',action='store_true',help='Retire legacy HKCR CLSID aliases replaced by captured physical registrations; no physical hive merging')
    args=parser.parse_args()
    if args.output.resolve()==args.report.resolve() or args.output.exists() or args.report.exists():parser.error('Expected new, distinct output and report paths')
    raw,extra=args.base.read_bytes(),args.captured.read_bytes()
    merged,report=merge(parse_snapshot(raw),json.loads(extra),args.view,prefer_captured_classes=args.prefer_captured_classes)
    encoded=write_reg(merged)
    report.update(base_sha256=hashlib.sha256(raw).hexdigest(),captured_sha256=hashlib.sha256(extra).hexdigest(),
                  result_sha256=hashlib.sha256(encoded).hexdigest(),keys=len(merged['keys']))
    for path in (args.output,args.report):path.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('xb') as stream:stream.write(encoded)
    with args.report.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=True,indent=2)
    print(json.dumps(dict(keys=len(merged['keys']),overrides=len(report['overrides']),sha256=report['result_sha256'])))


if __name__=='__main__':main()
