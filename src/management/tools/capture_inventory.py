"""Build a review inventory from Capture logs; never reads or copies host resources."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.capture_inventory import analyze,markdown


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--output',type=Path,help='New JSON report path; existing reports are never overwritten')
    args=parser.parse_args(); bundle=load(args.config,check_files=False)
    if bundle['config']['application']['mode']!='capture': parser.error('Expected a Capture configuration')
    target=args.output or bundle['root']/'.ntbox/reports/capture-inventory.json'
    md=target.with_suffix('.md')
    if target.suffix.lower()!='.json' or target.exists() or md.exists(): parser.error('Expected new .json and .md output paths')
    paths=[]
    for prefix in ('files','registry','com'): paths.extend(bundle['paths']['logs'].glob(prefix+'-*.jsonl'))
    report=analyze(paths)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('x',encoding='utf-8') as stream: stream.write(json.dumps(report,ensure_ascii=True,indent=2)+'\n')
    with md.open('x',encoding='utf-8') as stream: stream.write(markdown(report))
    print(f"{report['events']} events, {len(report['resources'])} resources; review: {md}")
    return 2 if report['trace_incomplete'] else 0


if __name__=='__main__': sys.exit(main())
