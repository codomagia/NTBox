"""Development preparation bridge for standalone Studio drafts.

Read a hash-bound draft, validate through the shared bundle loader, and create
only a new portable copy. Never rewrite the live TOML/plans or user state.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tomllib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load,local
from ntbox.profile_preparation import dumps_config
from tools.package_manual import create

ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent


def read_draft(path):
    path=Path(path).resolve();raw=path.read_bytes()
    if (path.parent/'INCOMPLETE').exists():raise ValueError('Draft creation is incomplete')
    report=json.loads((path.parent/'draft.json').read_bytes())
    if report.get('format')!='ntbox-studio-draft' or report.get('version')!=1:
        raise ValueError('Expected NTBox Studio draft version 1')
    source=Path(report['source_config']).resolve()
    if source.name!='ntbox.toml':raise ValueError('Expected source ntbox.toml')
    if hashlib.sha256(source.read_bytes()).hexdigest()!=report['source_sha256']:
        raise ValueError('Source configuration changed since draft creation; reopen it in Studio')
    if hashlib.sha256(raw).hexdigest()!=report['draft_sha256']:
        raise ValueError('Draft hash mismatch')
    data=tomllib.loads(raw.decode('utf-8'))
    # Validate relative resources against the actual source root with the same
    # loader as the CLI. A unique temporary sibling config is removed afterward.
    with tempfile.NamedTemporaryFile(prefix='.studio-check-',suffix='.toml',dir=source.parent,delete=False) as file:
        temporary=Path(file.name);file.write(dumps_config(data).encode('utf-8'))
    try:bundle=load(temporary)
    finally:temporary.unlink()
    prepared=report.get('prepared_resources')
    if prepared is not None:
        from ntbox.capture_export import no_reparse,digest
        for name in ('snapshot','path_rules'):
            original=report['resource_sources'][name]
            if digest(Path(original['path']))!=original['sha256']:raise ValueError('Source registry/path policy changed since draft creation')
        def verified(item):
            resource=local(path.parent,item['path']);no_reparse(resource)
            if not resource.is_file() or digest(resource)!=item['sha256']:raise ValueError('Prepared resource hash mismatch')
            return resource
        for name in ('snapshot','path_rules'):bundle['paths'][name]=verified(prepared[name])
        files=[]
        for item in prepared['files']:
            target=local(source.parent,item['target'])
            if not target.is_relative_to(bundle['paths']['payload']):raise ValueError('Prepared file must target payload')
            if any(target==bundle['paths'][name] or target.is_relative_to(bundle['paths'][name]) for name in ('state','logs')):raise ValueError('Prepared file overlaps mutable storage')
            files.append(dict(path=verified(item),target=item['target'],sha256=item['sha256']))
        bundle['prepared_files']=files
        bundle['expected_files']=prepared.get('expected_files',[])
    return source,data,report,bundle


def validate_copy_layout(bundle):
    source=bundle['root']/'ntbox.toml'
    # The existing manual packager copies complete resource directories. Refuse
    # layouts that would pull live state/logs/drafts into a supposedly fresh copy.
    mutable=[bundle['paths'][name] for name in ('state','logs')]+[source.parent/'.ntbox/studio']
    for name in ('payload','working_directory'):
        resource=bundle['paths'][name]
        if any(path==resource or path.is_relative_to(resource) or resource.is_relative_to(path) for path in mutable):
            raise ValueError('Preview preparation requires payload and working_directory separate from state, logs and Studio drafts')


def prepare(draft,destination,allow_unresolved_paths=False):
    source,data,report,bundle=read_draft(draft)
    destination=Path(destination).resolve()
    validate_copy_layout(bundle)
    # Normal CLI defaults remain strict. An unresolved profile needs an explicit UI checkbox.
    # Always inspect the selected executable: a draft may change its architecture.
    import struct
    with bundle['paths']['executable'].open('rb') as executable:
        header=executable.read(64)
        if len(header)!=64 or header[:2]!=b'MZ':raise ValueError('Expected application PE')
        offset=struct.unpack_from('<I',header,60)[0]
        executable.seek(offset);coff=executable.read(6)
    if len(coff)!=6 or coff[:4]!=b'PE\0\0':raise ValueError('Expected application PE')
    machine=struct.unpack_from('<H',coff,4)[0]
    arch={0x14c:'x86',0x8664:'x64'}.get(machine)
    if arch is None:raise ValueError('Unsupported application architecture')
    if report.get('prepared_resources') is not None and report.get('architecture')!=arch:raise ValueError('Prepared resource architecture differs from application')
    extra=dict(extra_files=bundle['prepared_files'],expected_files=bundle['expected_files']) if 'prepared_files' in bundle else {}
    result=create(source,destination,arch=arch,allow_unresolved_paths=allow_unresolved_paths,
        configuration=data,resource_overrides={k:bundle['paths'][k] for k in ('snapshot','path_rules')},**extra)
    out=destination/'.ntbox/reports/studio-preparation.json'
    out.write_text(json.dumps(dict(format='ntbox-studio-preparation',version=1,
        source_config=str(source),source_sha256=report['source_sha256'],draft_sha256=report['draft_sha256'],
        source_changed=False,fresh_state=True,user_projects_copied=False,
        architecture=arch,development_backend=True,prepared_resources=report.get('prepared_resources'),
        resource_sources=report.get('resource_sources')),indent=2),encoding='utf-8')
    return dict(destination=str(destination),files=len(result['files']),source_changed=False,fresh_state=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--draft',type=Path,required=True)
    parser.add_argument('--destination',type=Path,required=True)
    parser.add_argument('--allow-unresolved-paths',action='store_true')
    args=parser.parse_args()
    try:print(json.dumps(prepare(args.draft,args.destination,args.allow_unresolved_paths)))
    except Exception as error:
        print(str(error),file=sys.stderr);sys.exit(1)
