"""Evidence-bound exact selection and independent drafts from completed exports."""
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
import ntpath
import os
from pathlib import Path
import shutil

from ntbox.bundle import load,local
from ntbox.capture_export import checked_inventory,resource_identity,select,check_policy_binding,digest,no_reparse,write_reg,under
from ntbox.environment_sample import compare
from ntbox.native_profile import parse_snapshot
from ntbox.profile_preparation import dumps_config
from ntbox.registry_ownership import resolve
from ntbox.registry_snapshot import index as registry_index
from ntbox.workspace import require_external


def read_input(path):
    path=Path(path).resolve();no_reparse(path);raw=path.read_bytes()
    return json.loads(raw),dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())


def save(path,data):
    with path.open('x',encoding='utf-8') as stream:json.dump(data,stream,ensure_ascii=True,indent=2)


def unchanged(sources):
    for source in sources.values():
        if digest(Path(source['path']))!=source['sha256']:raise ValueError('Pipeline input changed during operation')


def selection_from_diff(inventory_path,baseline_path,working_path,output):
    output=require_external(output)
    if output.exists():raise ValueError('Output exists; refusing overwrite')
    inventory,inventory_hash=checked_inventory(Path(inventory_path).resolve())
    baseline,left=read_input(baseline_path);working,right=read_input(working_path)
    difference=compare(baseline,working)
    if difference['inventory_sha256']!=inventory_hash:raise ValueError('Samples belong to another inventory')
    if difference['trace_incomplete']:raise ValueError('Incomplete trace cannot generate selection')
    if len(difference['resources'])!=len(inventory['resources']):raise ValueError('Sample and inventory resource lists differ')
    rows=[]
    for index,(row,resource) in enumerate(zip(difference['resources'],inventory['resources'])):
        if row['resource']!=index or row['identity']!=resource_identity(resource):raise ValueError('Sample identity differs from inventory')
        decision={'host-candidate':'exclude','virtualize-candidate':'include','review':'review'}[row['decision']]
        expected=None
        if decision=='include':
            expected={k:row['working'][k] for k in ('status','bytes','sha256','type') if k in row['working']}
        rows.append(dict(resource=index,identity=row['identity'],decision=decision,reason=row['reason'],expected=expected))
    policy=dict(version=2,inventory_sha256=inventory_hash,resources=rows)
    plan=select(inventory,policy)
    sources=dict(inventory=dict(path=str(Path(inventory_path).resolve()),sha256=inventory_hash),baseline=left,working=right)
    unchanged(sources);checked_inventory(Path(inventory_path).resolve())
    output.mkdir(parents=True)
    save(output/'selection.json',policy);save(output/'difference.json',difference)
    report=dict(format='ntbox-resource-selection',version=1,sources=sources,results=plan,
        summary={action:sum(r['decision']==action for r in rows) for action in ('include','exclude','review')},
        active_profile_changed=False,baseline_cleanliness='user-supplied-not-detected',resource_bytes_captured=False)
    save(output/'selection-report.json',report)
    return dict(output=str(output),summary=report['summary'],active_profile_changed=False,
        artifacts=[str(output/'selection-report.json'),str(output/'selection.json'),str(output/'difference.json')])


def verified_archive(folder):
    folder=Path(folder).resolve();no_reparse(folder)
    manifest,manifest_source=read_input(folder/'manifest.json')
    inventory,inv_source=read_input(folder/'inventory.json');policy,policy_source=read_input(folder/'selection.json')
    if manifest.get('version')!=1 or manifest.get('status')!='complete' or (folder/'INCOMPLETE').exists():raise ValueError('A completed export is required')
    if policy.get('version')!=2:raise ValueError('Draft preparation requires exact selection version 2')
    if inv_source['sha256']!=manifest['inventory_sha256'] or policy_source['sha256']!=manifest['policy_sha256']:raise ValueError('Archive input hash mismatch')
    check_policy_binding(policy,inv_source['sha256']);plan=select(inventory,policy)
    results=manifest['results']
    if len(results)!=len(plan):raise ValueError('Archive result list differs')
    registry={}
    for artifact in manifest['registry_artifacts']:
        path=local(folder,artifact['path']);no_reparse(path)
        if digest(path)!=artifact['sha256']:raise ValueError('Registry artifact hash mismatch')
        if path.suffix=='.json':
            data=json.loads(path.read_bytes());view=data['view']
            if view not in (32,64) or type(view) is not int:raise ValueError('Invalid archive registry view')
            for key in data['keys']:
                for value in key['values']:
                    identity=(view,key['path'].casefold(),value['name'].casefold())
                    if identity in registry:raise ValueError('Duplicate archive registry value')
                    registry[identity]=dict(value)
    selected=[];registry_used=set()
    for row,result,resource in zip(plan,results,inventory['resources']):
        if any(result.get(k)!=row[k] for k in row):raise ValueError('Archive decision differs from selection')
        if row['decision']!='include':
            if result.get('status')!='not-selected':raise ValueError('Unexpected unselected archive resource')
            continue
        if result.get('status')!='exported':raise ValueError('Selected resource is not exported')
        expected=row['expected'];entry=dict(resource=resource,index=row['resource'],expected=expected)
        if resource['kind']=='file':
            path=local(folder,result['target']);no_reparse(path)
            if not path.is_file() or path.stat().st_size!=expected['bytes'] or digest(path)!=expected['sha256']:raise ValueError('Captured file fingerprint mismatch')
            entry['file']=path
        else:
            identity=(resource['view'],resource['key'].casefold(),resource['value'].casefold())
            value=registry[identity];raw=bytes.fromhex(value['data_hex'])
            if (value['type'],len(raw),hashlib.sha256(raw).hexdigest())!=(expected['type'],expected['bytes'],expected['sha256']):raise ValueError('Captured registry fingerprint mismatch')
            entry['value']=value;registry_used.add(identity)
        selected.append(entry)
    if registry_used!=set(registry):raise ValueError('Unselected registry values in archive')
    return selected,dict(manifest=manifest_source,inventory=inv_source,selection=policy_source)


def profile_from_export(config,archive,output,arch='x86',registry_working=None):
    output=require_external(output)
    if output.exists():raise ValueError('Output exists; refusing overwrite')
    if arch not in ('x86','x64'):raise ValueError('Unsupported architecture')
    bundle=load(config);source=bundle['root'];data=deepcopy(bundle['config'])
    if data['application']['mode']!='portable':raise ValueError('A portable template is required')
    selected,sources=verified_archive(archive)
    archive_policy=json.loads(Path(sources['selection']['path']).read_bytes())
    view=32 if arch=='x86' else 64
    if any(e['resource']['kind']=='registry' and e['resource']['view']!=view for e in selected):raise ValueError('Selected registry views differ from the single-view runtime; create separate architecture drafts')
    sources['config']=dict(path=str(Path(config).resolve()),sha256=digest(Path(config)))
    sources['snapshot']=dict(path=str(bundle['paths']['snapshot']),sha256=digest(bundle['paths']['snapshot']))
    sources['path_rules']=dict(path=str(bundle['paths']['path_rules']),sha256=digest(bundle['paths']['path_rules']))
    base=parse_snapshot(bundle['paths']['snapshot'].read_bytes())
    keys={k['path'].casefold():deepcopy(k) for k in base['keys']}
    owned,_=resolve(bundle,view);support=[]
    physical=None
    if registry_working is not None:
        physical,sources['registry_working']=read_input(registry_working)
        if physical.get('complete') is not True or physical.get('issues'):raise ValueError('Complete physical registry snapshot required')
        registry_index(physical)
    for entry in selected:
        r=entry['resource']
        if r['kind']!='registry':continue
        key=r['key'];folded=key.casefold()
        if not (folded in keys and any(under(key,prefix) for prefix in owned)):
            if physical is None:raise ValueError('New registry ownership requires --registry-working with full selected key contents: '+key)
            physical_keys={k['path'].casefold():k for root in physical['roots'] if root['scope']['view']==view for k in root['keys']}
            if folded not in physical_keys:raise ValueError('Selected key is absent from the complete registry snapshot: '+key)
            for path,record in physical_keys.items():
                if under(path,folded):keys[path]=deepcopy(record)
            if not any(under(key,prefix) for prefix in owned):
                data['registry']['owned_keys'].append(key);owned.append(key)
            support.append(dict(key=key,view=view,reason='whole-subtree-needed-for-key-level-routing'))
        record=keys[folded]
        if physical is not None:
            matches=[v for root in physical['roots'] if root['scope']['view']==view for k in root['keys'] if k['path'].casefold()==folded for v in k['values'] if v['name'].casefold()==r['value'].casefold()]
            if not matches or (matches[0]['type'],bytes.fromhex(matches[0]['data_hex']))!=(entry['value']['type'],bytes.fromhex(entry['value']['data_hex'])):raise ValueError('Physical snapshot differs from exported working value')
        record['values']=[v for v in record['values'] if v['name'].casefold()!=r['value'].casefold()]+[entry['value']]
    policy=json.loads(bundle['paths']['path_rules'].read_bytes())
    copies=[];mappings=[];targets={}
    for entry in selected:
        if entry['resource']['kind']!='file':continue
        original=entry['resource']['path'];target=None;covered=False
        for rule in sorted(data.get('redirects',[]),key=lambda r:-len(r['source'])):
            prefix=ntpath.normpath(os.path.expandvars(rule['source']))
            if under(original,prefix):
                suffix=original[len(prefix.rstrip('\\')):].lstrip('\\')
                target=rule['target'].rstrip('/')+('/'+suffix.replace('\\','/') if suffix else '')
                covered=True;break
        if target is None:
            parent=hashlib.sha256(ntpath.dirname(original).casefold().encode('utf-8')).hexdigest()[:16]
            target=data['storage']['payload'].rstrip('/')+'/_ntbox_capture/'+parent+'/'+ntpath.basename(original)
        destination=local(source,target)
        if not destination.is_relative_to(bundle['paths']['payload']) or any(destination==bundle['paths'][name] or destination.is_relative_to(bundle['paths'][name]) for name in ('state','logs')):raise ValueError('Captured file target must be immutable payload: '+target)
        signature=entry['expected']['sha256'];folded=target.casefold()
        if folded in targets and targets[folded]!=signature:raise ValueError('Captured file target collision')
        targets[folded]=signature
        if not covered:data.setdefault('redirects',[]).append(dict(source=original,target=target))
        prefixes=policy['prefixes']
        prefixes[:]=[r for r in prefixes if r['source'].casefold()!=original.casefold()]
        prefixes.append(dict(source=original,target=target))
        if destination==bundle['paths']['executable'] and (not destination.is_file() or digest(destination)!=signature):raise ValueError('Replacing the application executable requires a separate source template')
        if not destination.is_file() or digest(destination)!=signature:copies.append(dict(path='resources/files/'+str(entry['index']),target=target,sha256=signature,file=entry['file']))
        mappings.append(dict(resource=entry['index'],source=original,target=target))
    if len(data.get('redirects',[]))>32:raise ValueError('Capture draft exceeds runtime limit of 32 file redirects')
    unchanged(sources)
    # Revalidate archive data immediately before copying; selected bytes are also
    # checked after the copy. No original live resource is read here.
    verified_archive(archive)
    output.mkdir(parents=True);(output/'resources').mkdir()
    (output/'INCOMPLETE').write_text('Draft creation in progress. Do not prepare this directory.\n',encoding='utf-8')
    prepared={}
    for kind,relative,raw in (('snapshot','resources/base.reg',write_reg(dict(keys=list(keys.values())))),('path_rules','resources/paths.json',json.dumps(policy,ensure_ascii=True,indent=2).encode('utf-8'))):
        path=output/relative;path.write_bytes(raw);prepared[kind]=dict(path=relative,sha256=digest(path))
    files=[]
    for item in copies:
        path=output/item['path'];path.parent.mkdir(exist_ok=True);shutil.copy2(item['file'],path)
        if digest(path)!=item['sha256']:raise ValueError('Captured file changed during draft creation')
        files.append({k:item[k] for k in ('path','target','sha256')})
    prepared['files']=files
    prepared['expected_files']=[dict(target=m['target'],sha256=targets[m['target'].casefold()]) for m in mappings]
    raw=dumps_config(data).encode('utf-8');(output/'ntbox.toml').write_bytes(raw)
    metadata=dict(format='ntbox-studio-draft',version=1,source_config=str(Path(config).resolve()),
        source_sha256=sources['config']['sha256'],draft_sha256=hashlib.sha256(raw).hexdigest(),
        created_utc=datetime.now(timezone.utc).isoformat(),active_profile_changed=False,
        architecture=arch,prepared_resources=prepared,resource_sources=sources)
    save(output/'draft.json',metadata)
    report=dict(format='ntbox-profile-from-export',version=1,architecture=arch,sources=sources,
        file_mappings=mappings,supporting_subtrees=support,selected_resources=len(selected),
        review_resources=[r['resource'] for r in archive_policy['resources'] if r['decision']=='review'],
        excluded_resources=[r['resource'] for r in archive_policy['resources'] if r['decision']=='exclude'],
        source_registry_retained=True,source_policy_retained=True,all_policy_automatic=False,
        active_profile_changed=False,portable_created=False,
        limitations=['Template registry and policy are retained; this is an additive draft.',
            'New key routing copies its full physical subtree, including supporting values.',
            'Review resources stay unselected; retained template resources are not minimized.',
            'Only one registry view is supported per architecture draft.'])
    save(output/'profile-resources.json',report)
    (output/'INCOMPLETE').unlink()
    return dict(draft=str(output/'ntbox.toml'),output=str(output),selected_resources=len(selected),
        all_policy_automatic=False,active_profile_changed=False,
        artifacts=[str(output/'profile-resources.json'),str(output/'ntbox.toml')])
