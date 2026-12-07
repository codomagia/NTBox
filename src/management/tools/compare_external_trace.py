"""Compare independent Procmon CSV recordings; never launch or modify the target."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.external_trace import analyze, compare, markdown


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ('baseline', 'portable'):
        parser.add_argument('--' + side, type=Path, required=True)
        parser.add_argument('--' + side + '-pid', type=int, action='append', required=True)
        parser.add_argument('--' + side + '-root')
        parser.add_argument('--' + side + '-encoding')
    parser.add_argument('--max-rows', type=int, default=500000)
    parser.add_argument('--output', type=Path, required=True, help='New report directory; must not exist')
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError('Output directory already exists')
        reports = [analyze(getattr(args, side), getattr(args, side + '_pid'),
                           app_root=getattr(args, side + '_root'),
                           encoding=getattr(args, side + '_encoding'), max_rows=args.max_rows)
                   for side in ('baseline', 'portable')]
        report = compare(*reports)
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / 'comparison.json').write_text(json.dumps(report, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
        (args.output / 'comparison.md').write_text(markdown(report), encoding='utf-8')
    except (ValueError, OSError, UnicodeError, LookupError) as error:
        parser.exit(2, str(error) + '\n')
    print(json.dumps(dict(differences=len(report['differences']), analysis_incomplete=report['analysis_incomplete'],
                          output=str(args.output)), ensure_ascii=True))
    return 2 if report['analysis_incomplete'] else 0


if __name__ == '__main__':
    sys.exit(main())
