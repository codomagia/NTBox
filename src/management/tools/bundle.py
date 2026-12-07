"""Initialize or validate a standalone NTBox folder; does not launch executables."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import initialize, load

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    init.add_argument('folder', type=Path)
    init.add_argument('--exe', required=True)
    init.add_argument('--id', required=True)
    init.add_argument('--mode', choices=('portable','capture'), default='portable')
    init.add_argument('--project-file', type=Path, help='Current Lab project.json')
    validate = commands.add_parser('validate')
    validate.add_argument('config', type=Path)
    args = parser.parse_args()
    config = initialize(args.folder, args.exe, args.id, mode=args.mode, project_file=args.project_file) if args.command == 'init' else args.config
    result = load(config)
    print(json.dumps({'application': result['config']['application']['id'], 'configuration_valid': True,
                      'runtime_ready': False, 'root': str(result['root'])}, ensure_ascii=False))
