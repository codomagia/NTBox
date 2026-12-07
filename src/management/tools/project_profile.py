"""Headless working-profile operations shared by Studio and AI automation."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.working_profile import status, import_profile, read_file, save_file, save_settings, preview, apply, recover


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['status','import','read','save','settings','preview','apply','recover','composition'])
    parser.add_argument('--project',type=Path,required=True);parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--file');parser.add_argument('--input',type=Path);parser.add_argument('--revision');parser.add_argument('--preview-id')
    args=parser.parse_args()
    try:
        if args.operation=='composition':
            from ntbox.composition import operate
            if args.input is None:raise ValueError('Missing --input JSON composition request')
            result=operate(args.project,args.bundle,json.loads(args.input.read_text(encoding='utf-8-sig')))
        elif args.operation=='status':result=status(args.project,args.bundle)
        elif args.operation=='import':result=import_profile(args.project,args.bundle,expected_revision=args.revision)
        elif args.operation=='read':result=read_file(args.project,args.bundle,args.file)
        elif args.operation=='save':
            if args.input is None:raise ValueError('Missing --input UTF-8 text file')
            result=save_file(args.project,args.bundle,args.file,args.input.read_text(encoding='utf-8-sig'),args.revision)
        elif args.operation=='settings':
            if args.input is None:raise ValueError('Missing --input JSON settings patch')
            result=save_settings(args.project,args.bundle,json.loads(args.input.read_text(encoding='utf-8-sig')),args.revision)
        elif args.operation=='preview':result=preview(args.project,args.bundle)
        elif args.operation=='apply':result=apply(args.project,args.bundle,args.preview_id or '')
        else:result=recover(args.project,args.bundle,args.preview_id or '')
        print(json.dumps(dict(success=True,result=result),ensure_ascii=True));return 0
    except Exception as error:
        print(json.dumps(dict(success=False,error=str(error),error_type=type(error).__name__),ensure_ascii=True));return 1


if __name__=='__main__':sys.exit(main())
