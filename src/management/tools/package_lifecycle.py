"""Package a native capture bundle or a portable runtime test bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import warnings
import zlib
ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.workspace import require_external,artifact
from ntbox.native_profile import compile_base, identity
from ntbox.file_plan import compile_redirects, compile_trace
from ntbox.com_plan import compile_com
from ntbox.state_access import access_paths
from ntbox.com_registry import resolve as resolve_com
from ntbox.registry_ownership import resolve as resolve_ownership


def wide(text, capacity):
    raw=text.encode('utf-16-le')
    if '\0' in text or len(raw)>=capacity*2:
        raise ValueError('Launch plan string exceeds capacity')
    return raw+b'\0'*(capacity*2-len(raw))


def package(config,arch='x64',*,allow_unresolved_paths=False,project_identity=None,resource_root=None,output_root=None):
    require_external(Path(config).parent)
    config=Path(config).resolve(); bundle=load(config,check_files=resource_root is None)
    if resource_root is not None:
        from ntbox.bundle import local
        resources=Path(resource_root).resolve();data=bundle['config'];inputs=bundle['paths']
        paths={name:local(resources,value) for name,value in data['storage'].items()}
        paths.update(snapshot=inputs['snapshot'],path_rules=inputs['path_rules'])
        paths.update({name:local(resources,data['application'][name]) for name in ('executable','working_directory')})
        for name in ('executable','payload','working_directory'):
            if not paths[name].exists():raise ValueError('Missing application resource: '+name)
        bundle=dict(bundle,root=resources,paths=paths)
    root=bundle['root'];out=require_external(output_root) if output_root is not None else root
    if config.name!='ntbox.toml': raise ValueError('Expected ntbox.toml in bundle root')
    app=bundle['config']['application']; paths=bundle['paths']
    named=app.get('bootstrap')=='named-export'
    if named and arch!='x64': raise ValueError('Named-export bootstrap currently requires x64')
    if app.get('instance_policy')=='chrome-profile' and app.get('bootstrap')=='export-proxy' and arch!='x64':
        raise ValueError('Chrome profile VERSION.dll bootstrap requires x64')
    entry_plan=None
    if named:
        from ntbox.bundle import local
        module=local(root,app['bootstrap_module']).relative_to(root).as_posix()
        symbol=app['bootstrap_export'].encode('ascii')
        entry_plan=struct.pack('<4sI',b'NBE1',1)+hashlib.sha256(config.read_bytes()).digest()+wide(module,1024)+symbol+b'\0'*(128-len(symbol))
    view=32 if arch=='x86' else 64
    capture=app['mode']=='capture'
    processes=bundle['config'].get('processes',{})
    process_flags=(1 if app['children']=='none' else 0)|(2 if processes.get('restricted_token')=='host' else 0)|(4 if processes.get('prefer_system32',False) else 0)
    portable_versions = {'native': 3, 'firefox-profile': 4, 'chrome-profile': 5, 'brave-profile': 5}
    launch_version = 2 if capture else portable_versions[app.get('instance_policy', 'native')]
    process_plan=struct.pack('<4sII',b'NBP1',1,process_flags)+hashlib.sha256(config.read_bytes()).digest()
    profile=hashlib.sha256(config.read_bytes()).hexdigest() if capture else identity(config.read_bytes(),paths['snapshot'].read_bytes(),paths['path_rules'].read_bytes(),view)
    if capture:
        base=b''; report={'mode':'capture','directories':[],'unresolved_paths':[]}
        owned=[];ownership_report=None
    else:
        owned,ownership_report=resolve_ownership(bundle,view)
        base,report=compile_base(bundle,profile,view,allow_unresolved_paths=allow_unresolved_paths,owned_keys=owned)
    redirects=struct.pack('<4sI',b'NBF1',0) if capture else compile_redirects(bundle)
    trace=compile_trace(bundle)
    registry_trace=compile_trace(bundle,registry=True)
    com_entries,com_report=([],None) if capture else resolve_com(bundle,arch)
    com_plan,com_manifests=(struct.pack('<4sI',b'NBC1',0),{}) if capture else compile_com(bundle,arch,com_entries)
    if report['unresolved_paths']:
        warnings.warn(f"Preserving {len(report['unresolved_paths'])} unresolved registry paths; "
                      'see .ntbox/reports/native-profile.json',stacklevel=2)
    access = access_paths(bundle['config'], root, paths['state'])
    directories=set(report['directories']) | set(access)
    if not capture:
        for rule in bundle['config'].get('redirects',[]):
            parent=(root/rule['target']).resolve().parent
            if parent.is_relative_to(paths['state']):
                directories.add(parent.relative_to(root).as_posix())
    directories=sorted(directories)
    report['directories']=directories
    if len(directories)>32: raise ValueError('Too many state directories')
    directory_plan=struct.pack('<4sI',b'NBD1',len(directories))+b''.join(wide(p,1024) for p in directories)
    plan=struct.pack('<4sI',b'NBL1',launch_version)+hashlib.sha256(config.read_bytes()).digest()
    for name in ('executable','working_directory','state'):
        plan+=wide(paths[name].relative_to(root).as_posix(),1024)
    plan+=wide(subprocess.list2cmdline(app['arguments']),8192)+wide(profile,65)
    if len(owned)>16384: raise ValueError('At most 16384 owned roots supported')
    ownership=struct.pack('<4sI',b'NBO1',len(owned))+b''.join(wide(k,512) for k in owned)
    binaries=artifact('native',arch=arch,root=ROOT)
    sources=[binaries/'Start.exe',binaries/'ntbox_broker.exe']
    sources.append(binaries/'ntbox_runtime.dll')
    if capture: sources=[sources[0],sources[2]]
    for source in sources:
        if not source.is_file(): raise ValueError(f'Build first: {source}')
    targets=[out/'Start.exe',out/'.ntbox/runtime/ntbox_broker.exe',out/'.ntbox/runtime/ntbox_runtime.dll']
    if capture: targets=[targets[0],targets[2]]
    if app.get('bootstrap','launcher') in ('export-proxy','named-export'):
        sources=sources[1:];targets=targets[1:]
    sources.append(artifact('minhook_license',root=ROOT))
    targets.append(out/'.ntbox/runtime/licenses/MinHook.txt')
    if not capture and any('managed' in c for c in com_entries):
        helper=artifact('managed',root=ROOT)
        if not helper.is_file(): raise ValueError('Build managed bootstrap first: python scripts/build_managed.py')
        sources.append(helper); targets.append(out/'.ntbox/runtime/ntbox_managed.dll')
    if any((out/'.ntbox'/p).exists() for p in ('bootstrap.bin','processes.bin','launch.bin','owned.bin','base.bin','directories.bin','redirects.bin','trace.bin','registry-trace.bin','credentials.bin','state-access.bin','com.bin','com')):
        raise ValueError('Refusing to overwrite packaged plans')
    if any(p.exists() for p in targets): raise ValueError('Refusing to overwrite existing packaged launcher')
    if any((out/name).exists() for name in com_manifests): raise ValueError('Refusing to overwrite COM manifest')
    from ntbox.project_identity import for_output, validate
    project_identity=project_identity or for_output(root,app['id'])
    validate(project_identity,portable=True)
    targets[1].parent.mkdir(parents=True,exist_ok=True)
    for source,target in zip(sources,targets):
        target.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(source,target)
    (out/'.ntbox/launch.bin').write_bytes(plan)
    (out/'.ntbox/processes.bin').write_bytes(process_plan)
    credential_targets = bundle['config'].get('credentials', {}).get('targets', [])
    credential_records = b''.join(wide(name, 128) for name in credential_targets)
    credential_count = struct.pack('<I', len(credential_targets))
    credential_plan = b'NBK1' + credential_count
    credential_plan += struct.pack('<I', zlib.crc32(credential_count + credential_records))
    credential_plan += hashlib.sha256(config.read_bytes()).digest() + credential_records
    (out/'.ntbox/credentials.bin').write_bytes(credential_plan)
    if access:
        access_plan = struct.pack('<4sI', b'NBA1', len(access)) + plan[8:40]
        (out/'.ntbox/state-access.bin').write_bytes(access_plan + b''.join(wide(p,1024) for p in access))
    if entry_plan is not None: (out/'.ntbox/bootstrap.bin').write_bytes(entry_plan)
    if not capture:
        (out/'.ntbox/owned.bin').write_bytes(ownership)
        (out/'.ntbox/base.bin').write_bytes(base)
        (out/'.ntbox/directories.bin').write_bytes(directory_plan)
        (out/'.ntbox/redirects.bin').write_bytes(redirects)
    (out/'.ntbox/trace.bin').write_bytes(trace)
    (out/'.ntbox/registry-trace.bin').write_bytes(registry_trace)
    if not capture: (out/'.ntbox/com.bin').write_bytes(com_plan)
    for name,raw in com_manifests.items():
        target=out/name; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(raw)
    report_path=out/'.ntbox/reports/native-profile.json'
    report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if ownership_report is not None:
        (report_path.parent/'registry-ownership.json').write_text(json.dumps(ownership_report,indent=2),encoding='utf-8')
    if com_report is not None:
        (report_path.parent/'com-discovery.json').write_text(json.dumps(com_report,ensure_ascii=True,indent=2)+'\n',encoding='utf-8')
    # This is a newly prepared result (existing plans were rejected), not an update of state.
    (out/'.ntbox/project.json').write_text(json.dumps(project_identity,ensure_ascii=True,indent=2)+'\n',encoding='utf-8')
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('--arch',choices=['x86','x64'],default='x64')
    parser.add_argument('--allow-unresolved-paths',action='store_true',
        help='Preserve original unresolved registry paths and record them as unverified dependencies')
    args=parser.parse_args()
    print(package(args.config,args.arch,allow_unresolved_paths=args.allow_unresolved_paths))
    print('Capture bundles: Start.exe --capture. Portable test bundles: --lifecycle-test or --registry-test.')
