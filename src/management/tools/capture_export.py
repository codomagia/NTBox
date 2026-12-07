"""Export explicitly selected Capture resources into a new archive; never installs them."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.capture_export import export,preview


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory',type=Path,required=True)
    parser.add_argument('--selection',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--plan',action='store_true',help='Write a new selection preview JSON without reading host resources')
    args=parser.parse_args()
    if args.plan:
        result=preview(args.inventory,args.selection)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf-8') as stream: stream.write(json.dumps(result,ensure_ascii=True,indent=2)+'\n')
        print(f'Selection preview: {args.output}'); return 0
    result=export(args.inventory,args.selection,args.output)
    print(f"Export {result['status']}: {args.output/'manifest.json'}")
    return 0 if result['status']=='complete' else 2


if __name__=='__main__': sys.exit(main())
