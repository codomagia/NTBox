"""Headless development entry: deployment uses the shared NTBox CLI."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.workspace import artifact
CLI=artifact('cli',root=ROOT)


def deploy(bundle,arch,*,apply=False):
    if arch not in ('x86','x64'):raise ValueError('Unsupported architecture')
    if not CLI.is_file():raise ValueError('Build first: python scripts/build_operations.py')
    command=[str(CLI),'update','--bundle',str(Path(bundle).resolve()),'--source',str(ROOT),'--arch',arch,'--no-history']
    if apply:command.append('--apply')
    run=subprocess.run(command,capture_output=True,encoding='utf-8')
    result=json.loads(run.stdout)
    if run.returncode or result['status']!='completed':raise ValueError('; '.join(result['errors']))
    return result['result']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path)
    parser.add_argument('--arch',choices=['x86','x64'],required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args();print(json.dumps(deploy(args.bundle,args.arch,apply=args.apply),indent=2))
