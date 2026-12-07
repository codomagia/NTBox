"""Create an independent diagnostic copy; never run the copied application."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.workspace import require_external
from ntbox.native_profile import compile_base,identity
from tools.package_lifecycle import package


def digest(path):
    with path.open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()


def prepare(config,destination,arch='x86',*,allow_unresolved_paths=False):
    destination=require_external(destination)
    config=Path(config).resolve(); bundle=load(config); root=bundle['root']; paths=bundle['paths']
    destination=Path(destination).resolve(); payload=paths['payload']
    if destination.exists(): raise ValueError('Diagnostic destination already exists; refusing overwrite')
    if payload==root: raise ValueError('Diagnostic copy requires a dedicated payload directory')
    if destination.is_relative_to(payload) or root.is_relative_to(destination):
        raise ValueError('Diagnostic destination overlaps source resources')
    if not paths['executable'].is_relative_to(payload) or not paths['working_directory'].is_relative_to(payload):
        raise ValueError('Diagnostic copy requires executable and cwd inside payload')
    if arch not in ('x86','x64'): raise ValueError('Unsupported architecture')
    profile=identity(config.read_bytes(),paths['snapshot'].read_bytes(),paths['path_rules'].read_bytes(),32 if arch=='x86' else 64)
    data,report=compile_base(bundle,profile,32 if arch=='x86' else 64,allow_unresolved_paths=allow_unresolved_paths)
    del data
    files=[]; directories=[]
    def walk(path):
        info=path.stat()
        if path.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
            raise ValueError(f'Reparse point in diagnostic source: {path}')
        if path.is_dir():
            directories.append(path.relative_to(root))
            for child in sorted(path.iterdir()): walk(child)
        elif path.is_file(): files.append(path)
        else: raise ValueError('Unsupported source resource')
    walk(payload)
    for source in (config,paths['snapshot'],paths['path_rules']):
        if source not in files: files.append(source)
    destination.mkdir(parents=True)
    for relative in directories: (destination/relative).mkdir(parents=True,exist_ok=True)
    records=[]
    for source in files:
        relative=source.relative_to(root); target=destination/relative; target.parent.mkdir(parents=True,exist_ok=True)
        before=digest(source); shutil.copy2(source,target)
        if digest(target)!=before or digest(source)!=before:
            raise ValueError(f'Copy mismatch or changing source: {source}')
        records.append({'path':relative.as_posix(),'size':target.stat().st_size,'sha256':before})
    copied_identity=identity((destination/config.name).read_bytes(),
        (destination/paths['snapshot'].relative_to(root)).read_bytes(),
        (destination/paths['path_rules'].relative_to(root)).read_bytes(),32 if arch=='x86' else 64)
    if copied_identity!=profile: raise ValueError('Profile inputs changed during diagnostic preparation')
    package(destination/config.name,arch,allow_unresolved_paths=allow_unresolved_paths)
    manifest={'version':1,'source_config':str(config),'architecture':arch,'profile_id':profile,
              'files':records,'unresolved_paths':report['unresolved_paths'],'application_executed':False,
              'limitations':['Dedicated payload copy only; not a general installer capture.',
                             'Runtime coverage remains partial; preparation does not prove application compatibility.']}
    out=destination/'.ntbox/reports'; out.mkdir(parents=True,exist_ok=True)
    (out/'diagnostic-copy.json').write_text(json.dumps(manifest,ensure_ascii=True,indent=2),encoding='utf-8')
    return destination


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--arch',choices=['x86','x64'],default='x86')
    parser.add_argument('--allow-unresolved-paths',action='store_true')
    args=parser.parse_args(); print(prepare(args.config,args.directory,args.arch,allow_unresolved_paths=args.allow_unresolved_paths))


if __name__=='__main__': main()
