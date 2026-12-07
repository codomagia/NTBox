"""Compare resources without copying, trimming or modifying either application."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.resource_audit import inventory, compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--directory', action='append', help='Compare these complete subdirectories only')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error('Refusing to overwrite an existing report')
    report = compare(inventory(args.reference, args.directory), inventory(args.payload, args.directory))
    report.update(reference=str(args.reference.resolve()), payload=str(args.payload.resolve()),
                  directories=args.directory, clean_windows_baseline=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=True, indent=2)
        stream.write('\n')
    print(json.dumps(report['summary']))


if __name__ == '__main__': main()
