"""Inspect all imported in-process COM registrations, without changing the bundle."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.com_registry import discover


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--arch', choices=('x86', 'x64'), default='x86')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error('Refusing to overwrite existing report')
    report = discover(load(args.config), args.arch)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=True, indent=2)
        stream.write('\n')
    print(json.dumps(dict(classes=len(report['classes']), **report['summary'])))


if __name__ == '__main__': main()
