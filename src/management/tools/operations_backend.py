"""Explicit development adapter for the shared NTBox operation protocol."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.profile_preparation import candidate,dumps_config
from ntbox.workspace import require_external
from tools.package_manual import create
from tools.studio_backend import prepare,validate_copy_layout
from ntbox.capture_inventory import analyze,markdown,rebase
from ntbox.capture_export import export,preview
from ntbox.environment_sample import sample,compare
from ntbox.registry_snapshot import capture as registry_capture,difference as registry_difference
from ntbox.registry_snapshot import SnapshotRegistry
from ntbox.resource_pipeline import selection_from_diff,profile_from_export
from ntbox.pipeline_audit import audit as audit_profile
from ntbox.com_closure import run as com_closure
from ntbox.com_profile import create as profile_from_com


def execute(operation,bundle,output,*,draft=None,arch='x86',allow_unresolved_paths=False,
            logs=None,inventory=None,selection=None,label=None,baseline=None,working=None,scopes=None,archive=None,registry_working=None,snapshot=None,source_root=None,trace=None,pids=None,project_file=None):
    bundle=Path(bundle).resolve();output=require_external(output);config=bundle/'ntbox.toml'
    if operation=='profile-from-com':return profile_from_com(config,inventory,baseline,working,output,arch,draft=draft,trace=trace,pids=pids)
    if operation=='com-closure':return com_closure(config,inventory,snapshot,output,arch,trace=trace,pids=pids)
    if operation=='selection-from-diff':return selection_from_diff(inventory,baseline,working,output)
    if operation=='profile-from-export':return profile_from_export(config,archive,output,arch,registry_working)
    if operation=='audit-profile-draft':return audit_profile(config,draft,inventory,baseline,working,output,arch=arch,allow_unresolved_paths=allow_unresolved_paths,trace=trace,pids=pids)
    if operation.startswith(('environment-','registry-')):
        return environment(operation,output,inventory=inventory,label=label,baseline=baseline,working=working,scopes=scopes,snapshot=snapshot)
    if operation=='capture-rebase':return rebase(inventory,source_root,output)
    if operation.startswith('capture-'):
        return capture(operation,output,logs=logs,inventory=inventory,selection=selection,snapshot=snapshot)
    if operation=='prepare':
        if draft is None:raise ValueError('Missing --draft')
        # Bind the task's bundle to the hash-bound draft origin.
        from tools.studio_backend import read_draft
        source,*_=read_draft(draft)
        if source!=config:raise ValueError('Draft belongs to another bundle')
        return prepare(draft,output,allow_unresolved_paths)
    if operation=='package':
        validate_copy_layout(load(config))
        result=create(config,output,arch=arch,allow_unresolved_paths=allow_unresolved_paths,project_file=project_file)
        return dict(destination=str(output),files=len(result['files']),fresh_state=True,project_id=result['project_id'],build_id=result['build_id'])
    if operation=='prepare-profile':
        if output.exists():raise ValueError('Output exists; refusing overwrite')
        data,report=candidate(load(config),arch)
        raw=dumps_config(data).encode('utf-8');output.mkdir(parents=True)
        (output/'ntbox.toml').write_bytes(raw)
        metadata=dict(format='ntbox-studio-draft',version=1,source_config=str(config),
            source_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),draft_sha256=hashlib.sha256(raw).hexdigest(),
            created_utc=datetime.now(timezone.utc).isoformat(),active_profile_changed=False)
        (output/'draft.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        (output/'profile-preparation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        return dict(draft=str(output/'ntbox.toml'),report=str(output/'profile-preparation.json'),all_policy_automatic=report['all_policy_automatic'])
    raise ValueError('Unsupported development operation')


def capture(operation,output,*,logs=None,inventory=None,selection=None,snapshot=None):
    """Reuse evidence/export algorithms; never edit the active profile or host."""
    if output.exists():raise ValueError('Output exists; refusing overwrite')
    if operation=='capture-inventory':
        if logs is None or not Path(logs).is_dir():raise ValueError('Existing --logs directory required')
        if output.suffix.lower()!='.json':raise ValueError('Expected new .json output')
        md=output.with_suffix('.md')
        if md.exists():raise ValueError('Markdown output exists; refusing overwrite')
        paths=[p.resolve() for prefix in ('files','registry','com') for p in Path(logs).glob(prefix+'-*.jsonl')]
        report=analyze(paths)
        output.parent.mkdir(parents=True,exist_ok=True)
        with output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(report,ensure_ascii=True,indent=2)+'\n')
        with md.open('x',encoding='utf-8') as stream:stream.write(markdown(report))
        return dict(output=str(output),artifacts=[str(output),str(md)],events=report['events'],
            resources=len(report['resources']),trace_incomplete=report['trace_incomplete'],
            resource_bytes_captured=False,active_profile_changed=False,
            coverage=report['coverage'])
    if inventory is None or selection is None:raise ValueError('--inventory and --selection required')
    if operation=='capture-plan':
        if output.suffix.lower()!='.json':raise ValueError('Expected new .json output')
        report=preview(inventory,selection)
        output.parent.mkdir(parents=True,exist_ok=True)
        with output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(report,indent=2)+'\n')
        rows=report['results']
        return dict(output=str(output),artifacts=[str(output)],resources=len(rows),
            included=sum(r['decision']=='include' for r in rows),
            blocked=sum(r['blocked'] is not None for r in rows),
            review=sum(r['decision']=='review' for r in rows),resource_bytes_captured=False,
            active_profile_changed=False)
    if operation=='capture-export':
        report=export(inventory,selection,output,registry_snapshot=snapshot)
        return dict(output=str(output),artifacts=[str(output/'manifest.json')],
            export_status=report['status'],active_profile_changed=False,
            portable_created=False)
    raise ValueError('Unsupported capture operation')


def environment(operation,output,*,inventory=None,label=None,baseline=None,working=None,scopes=None,snapshot=None):
    if output.exists():raise ValueError('Output exists; refusing overwrite')
    if output.suffix.lower()!='.json':raise ValueError('Expected new .json output')
    sources={}
    def read(path,role):
        if path is None:raise ValueError('Missing --'+role)
        path=Path(path).resolve();raw=path.read_bytes()
        sources[role]=dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())
        return json.loads(raw)
    if operation in ('environment-sample','registry-snapshot'):
        if not isinstance(label,str) or not label.strip():raise ValueError('Nonempty --label required')
    if operation=='registry-snapshot':
        data=read(scopes,'scopes')
        if not isinstance(data,list) or not data:raise ValueError('Nonempty registry scopes array required')
        report=registry_capture(data,label)
        result=dict(complete=report['complete'],issues=len(report['issues']),
            keys=sum(len(r['keys']) for r in report['roots']),scope='selected-physical-registry-subtrees',
            baseline_cleanliness='user-supplied-not-detected')
    elif operation=='registry-compare':
        left=read(baseline,'baseline');right=read(working,'working')
        # Validate completeness explicitly: strings must not masquerade as booleans.
        for data in (left,right):
            if type(data.get('complete')) is not bool or not isinstance(data.get('issues'),list):
                raise ValueError('Invalid registry snapshot completeness')
            if data['complete'] and data['issues']:raise ValueError('Registry snapshot has unresolved issues')
        report=registry_difference(left,right)
        result=dict(complete=report['complete'],added_keys=len(report['added_keys']),
            removed_keys=len(report['removed_keys']),changed_values=len(report['values']),
            baseline_cleanliness='user-supplied-not-detected')
    elif operation in ('environment-sample','environment-project'):
        data=read(inventory,'inventory')
        # This inventory travels to the baseline machine; original trace paths
        # need not exist there. Both samples bind to its exact JSON bytes.
        if operation=='environment-project':
            saved=read(snapshot,'snapshot');registry=SnapshotRegistry(saved)
            report=sample(data,sources['inventory']['sha256'],saved['label'],registry,files=False)
            report.update(taken_utc=saved['taken_utc'],projected_utc=datetime.now(timezone.utc).isoformat(),
                timing='saved-registry-snapshot-not-trace-time',scope='traced-values-within-saved-registry-scopes')
        else:report=sample(data,sources['inventory']['sha256'],label)
        errors=sum(row['status']=='error' for row in report['resources'])
        result=dict(resources=len(report['resources']),sample_errors=errors,
            trace_incomplete=report['trace_incomplete'],scope=report['scope'],
            baseline_cleanliness='user-supplied-not-detected')
    elif operation=='environment-compare':
        report=compare(read(baseline,'baseline'),read(working,'working'))
        result=dict(resources=len(report['resources']),summary=report['summary'],
            trace_incomplete=report['trace_incomplete'],
            baseline_cleanliness=report['baseline_cleanliness'])
    else:raise ValueError('Unsupported environment operation')
    report['operation_sources']=sources
    for entry in sources.values():
        if hashlib.sha256(Path(entry['path']).read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Environment input changed during operation')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(report,ensure_ascii=True,indent=2)+'\n')
    result.update(output=str(output),artifacts=[str(output)],sources=sources,
        active_profile_changed=False,automatic_routing_applied=False)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['profile-from-com','com-closure','prepare-profile','prepare','package','capture-inventory','capture-plan','capture-export','environment-sample','environment-compare','registry-snapshot','registry-compare','selection-from-diff','profile-from-export','capture-rebase','environment-project','audit-profile-draft'])
    parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--draft',type=Path)
    for name in ('logs','inventory','selection','baseline','working','scopes','archive','registry-working','snapshot','source-root','trace','project-file'):parser.add_argument('--'+name,type=Path)
    parser.add_argument('--pids',help='Comma-separated positive runtime PIDs for external trace correlation')
    parser.add_argument('--label')
    parser.add_argument('--arch',choices=['x86','x64'],default='x86')
    parser.add_argument('--allow-unresolved-paths',action='store_true')
    args=parser.parse_args()
    try:print(json.dumps(execute(args.operation,args.bundle,args.output,draft=args.draft,arch=args.arch,allow_unresolved_paths=args.allow_unresolved_paths,
        logs=args.logs,inventory=args.inventory,selection=args.selection,label=args.label,baseline=args.baseline,working=args.working,scopes=args.scopes,archive=args.archive,registry_working=args.registry_working,snapshot=args.snapshot,source_root=args.source_root,project_file=args.project_file,trace=args.trace,pids=[int(v) for v in args.pids.split(',')] if args.pids else None)))
    except Exception as error:print(str(error),file=sys.stderr);sys.exit(1)
