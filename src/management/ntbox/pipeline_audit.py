"""Offline comparison of evidence and a prepared draft; no application launch."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

from ntbox.bundle import load
from ntbox.capture_export import checked_inventory,resource_identity,digest
from ntbox.com_registry import resolve as resolve_com
from ntbox.com_plan import compile_com
from ntbox.environment_sample import compare
from ntbox.native_profile import parse_snapshot,identity,compile_base
from ntbox.file_plan import compile_redirects
from ntbox.registry_ownership import resolve as resolve_owned
from ntbox.workspace import require_external


CLSID=re.compile(r'(?:^|\\)CLSID\\(\{[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\})(?:\\|$)',re.I)


def trace_classes(path,pids,known,capture):
    if not pids or any(type(pid) is not int or pid<=0 for pid in pids):raise ValueError('Explicit runtime PIDs required for external trace correlation')
    path=Path(path).resolve();before=digest(path);groups={};rows=0;seen=set();processes=set()
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream,strict=True)
        required=('Process Name','PID','Operation','Path','Result')
        if not reader.fieldnames or len(reader.fieldnames)!=len(set(reader.fieldnames)) or any(k not in reader.fieldnames for k in required):raise ValueError('Expected Procmon CSV columns')
        for row in reader:
            rows+=1
            if None in row or any(row[k] is None for k in required):raise ValueError('Malformed Procmon CSV row')
            pid=int(row['PID'])
            if pid not in pids:continue
            seen.add(pid);processes.add((pid,row['Process Name']))
            if not row['Operation'].startswith('Reg'):continue
            match=CLSID.search(row['Path'])
            if not match:continue
            clsid=match[1].casefold()
            item=groups.setdefault(clsid,dict(clsid=clsid,operations={},successful_reads=0,examples=[]))
            name=row['Operation']+' '+row['Result'];item['operations'][name]=item['operations'].get(name,0)+1
            if row['Result']=='SUCCESS' and row['Operation'] in ('RegOpenKey','RegQueryKey','RegQueryValue'):item['successful_reads']+=1
            if len(item['examples'])<3:item['examples'].append(dict(row=reader.line_num,pid=pid,path=row['Path'],operation=row['Operation'],result=row['Result']))
    if seen!=set(pids):raise ValueError('Runtime PID absent from external trace')
    if any(sum(p==pid for p,_ in processes)>1 for pid in seen):raise ValueError('Runtime PID has multiple process names')
    if digest(path)!=before:raise ValueError('External trace changed during audit')
    matched=[]
    for clsid,item in sorted(groups.items()):
        if clsid in known and item['successful_reads']:
            matched.append(dict(item,server=known[clsid],in_capture_activation=clsid in capture))
    return dict(source=dict(path=str(path),sha256=before),rows=rows,selected_pids=sorted(pids),
        processes=[dict(pid=pid,name=name) for pid,name in sorted(processes)],
        view_inferred=False,used_for_automatic_export=False,
        recording_relation='separate-recordings-not-merged',
        successful_known_classes=matched,
        known_classes_absent_from_capture_activation=[r for r in matched if not r['in_capture_activation']])


def audit(config,draft,inventory,baseline,working,output,*,arch='x86',allow_unresolved_paths=False,trace=None,pids=None):
    from tools.studio_backend import read_draft
    output=require_external(output)
    if output.exists() or output.suffix.lower()!='.json':raise ValueError('Expected new audit JSON')
    sources={}
    def read(path,role):
        path=Path(path).resolve();raw=path.read_bytes();sources[role]=dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())
        return json.loads(raw)
    inv=read(inventory,'inventory');checked,inv_hash=checked_inventory(Path(inventory).resolve())
    if checked!=inv:raise ValueError('Inventory changed while reading')
    working_data=read(working,'working')
    diff=compare(read(baseline,'baseline'),working_data)
    if diff['inventory_sha256']!=inv_hash or len(diff['resources'])!=len(inv['resources']):raise ValueError('Samples belong to another inventory')
    for row,resource in zip(diff['resources'],inv['resources']):
        if row['identity']!=resource_identity(resource):raise ValueError('Sample identity differs from inventory')
    source,data,metadata,candidate=read_draft(draft)
    if source!=Path(config).resolve():raise ValueError('Draft belongs to another source bundle')
    current=load(source);view=32 if arch=='x86' else 64
    if metadata.get('architecture',arch)!=arch:raise ValueError('Audit architecture differs from draft')
    for role,path in (('source_config',source),('draft',Path(draft)),('source_registry',current['paths']['snapshot']),('draft_registry',candidate['paths']['snapshot']),('draft_path_rules',candidate['paths']['path_rules'])):
        sources[role]=dict(path=str(path),sha256=digest(path))
    def values(bundle):
        parsed=parse_snapshot(bundle['paths']['snapshot'].read_bytes())
        return {k['path'].casefold():k for k in parsed['keys']},{(k['path'].casefold(),v['name'].casefold()):(v['type'],bytes.fromhex(v['data_hex'])) for k in parsed['keys'] for v in k['values']}
    current_keys,current_values=values(current);draft_keys,draft_values=values(candidate)
    findings=[];totals=Counter()
    for row in diff['resources']:
        resource=row['identity'];decision=row['decision'];totals[decision]+=1
        if resource['kind']!='registry' or resource.get('value') is None or resource['view']!=view or row['working']['status']!='value':continue
        key=(resource['key'].casefold(),resource['value'].casefold());expected=(row['working']['type'],bytes.fromhex(row['working']['data_hex']))
        present=current_values.get(key);draft_present=draft_values.get(key)
        finding=dict(resource=row['resource'],identity=resource,decision=decision,
            source_contains_working_bytes=present==expected,draft_contains_working_bytes=draft_present==expected)
        findings.append(finding)
    semantic=dict(added_keys=len(draft_keys.keys()-current_keys.keys()),removed_keys=len(current_keys.keys()-draft_keys.keys()),
        added_values=len(draft_values.keys()-current_values.keys()),removed_values=len(current_values.keys()-draft_values.keys()),
        changed_values=sum(current_values[k]!=draft_values[k] for k in current_values.keys()&draft_values.keys()))
    owned,_=resolve_owned(candidate,view)
    profile=identity(Path(draft).read_bytes(),candidate['paths']['snapshot'].read_bytes(),candidate['paths']['path_rules'].read_bytes(),view)
    base,base_report=compile_base(candidate,profile,view,allow_unresolved_paths=allow_unresolved_paths,owned_keys=owned)
    entries,_=resolve_com(candidate,arch);com,manifests=compile_com(candidate,arch,entries);redirects=compile_redirects(candidate)
    known={e['clsid'].casefold():e['server'] for e in entries}
    capture={r['clsid'].casefold() for r in inv['resources'] if r['kind']=='com' and r['observed_successfully']}
    correlation=trace_classes(trace,set(pids or []),known,capture) if trace is not None else None
    report=dict(format='ntbox-profile-evidence-audit',version=1,sources=sources,architecture=arch,
        selection_summary=dict(totals),value_comparison=findings,semantic_registry_difference=semantic,
        included_values_already_in_source=sum(r['decision']=='virtualize-candidate' and r['source_contains_working_bytes'] for r in findings),
        excluded_values_still_in_template=sum(r['decision']=='host-candidate' and r['source_contains_working_bytes'] for r in findings),
        review_reasons=dict(Counter(r.get('reason','none') for r in working_data['resources'] if r['status']=='review')),
        native=dict(base_keys=base_report['keys'],base_values=base_report['values'],bindings=base_report['bindings'],
            unresolved_paths=base_report['unresolved_paths'],unresolved_action=base_report['unresolved_action'],
            owned_roots=len(owned),com_classes=len(entries),com_manifest_count=len(manifests),
            base_bytes=len(base),com_bytes=len(com),redirect_bytes=len(redirects)),
        capture_activation_classes=len(capture),capture_activation_classes_in_profile=len(capture&known.keys()),
        external_correlation=correlation,additional_files_need_packaging=len(candidate.get('prepared_files',[])),
        baseline_cleanliness='not-proven; inspect known application values retained in baseline',
        baseline_and_capture_same_session_proven=False,native_plans_compiled=True,
        application_tested=False,payload_copy_created=False,active_profile_changed=False,
        source_policy_retained=True)
    for entry in sources.values():
        if digest(Path(entry['path']))!=entry['sha256']:raise ValueError('Audit input changed')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=True,indent=2)
    return dict(output=str(output),selection_summary=report['selection_summary'],native_plans_compiled=True,
        application_tested=False,active_profile_changed=False,semantic_registry_difference=semantic,
        artifacts=[str(output)])
