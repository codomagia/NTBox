"""JSON entry for the same installation workflow used by WPF and Projects CLI."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ntbox.preparation import Preparation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('status', 'navigate', 'configure', 'before', 'install', 'installed', 'after', 'runtime', 'selection', 'trace-import', 'build'))
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--input', type=Path)
    args = parser.parse_args()
    try:
        request = json.loads(args.input.read_text(encoding='utf-8-sig')) if args.input else None
        result = Preparation(args.project).run(args.operation, request)
        print(json.dumps(dict(success=True, result=result), ensure_ascii=True))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps(dict(success=False, error=str(error)), ensure_ascii=True))
        return 1


if __name__ == '__main__':
    sys.exit(main())
