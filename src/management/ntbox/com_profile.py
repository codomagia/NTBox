"""Baseline-aware additive drafts from replayed COM evidence; never edit the host."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import shutil

from ntbox.bundle import load
from ntbox.capture_export import digest, under, write_reg
from ntbox.com_closure import collect, PREFIXES
from ntbox.native_profile import parse_snapshot
from ntbox.profile_preparation import dumps_config
from ntbox.registry_ownership import resolve
from ntbox.registry_snapshot import SnapshotRegistry
from ntbox.resource_pipeline import read_input, save, unchanged
from ntbox.workspace import require_external


def signature(keys):
    return {k['path'].casefold(): {v['name'].casefold(): (v['type'],bytes.fromhex(v['data_hex']))
                                 for v in k['values']} for k in keys}


def create(config, inventory, baseline, working, output, arch='x86', *, draft=None, trace=None, pids=None):
    output = require_external(output)
    if output.exists(): raise ValueError('Output exists; refusing overwrite')
    config = Path(config).resolve()
    if arch not in ('x86','x64'): raise ValueError('Unsupported architecture')
    bundle = load(config); sources = {}; previous_metadata = None
    if draft is not None:
        from tools.studio_backend import read_draft
        source, _, previous_metadata, bundle = read_draft(draft)
        if source != config: raise ValueError('Draft belongs to another bundle')
        if previous_metadata.get('architecture',arch) != arch: raise ValueError('Draft architecture differs')
        for role, path in (('input_draft',Path(draft).resolve()), ('input_draft_metadata',Path(draft).resolve().parent/'draft.json')):
            sources[role] = dict(path=str(path), sha256=digest(path))
    if bundle['config']['application']['mode'] != 'portable': raise ValueError('A portable template is required')
    left, sources['baseline_registry'] = read_input(baseline)
    baseline_registry = SnapshotRegistry(left)
    bundle, selected, closure = collect(config,inventory,working,arch,trace=trace,pids=pids,bundle=bundle)
    for role, entry in closure['sources'].items():
        sources['working_registry' if role == 'snapshot' else role] = entry
    sources['snapshot'] = dict(path=str(bundle['paths']['snapshot']),sha256=digest(bundle['paths']['snapshot']))
    data = deepcopy(bundle['config']); view = 32 if arch == 'x86' else 64
    keys = {k['path'].casefold(): deepcopy(k) for k in parse_snapshot(bundle['paths']['snapshot'].read_bytes())['keys']}
    owned, _ = resolve(bundle,view)
    baseline_subtrees = {n['root'].casefold():[] for n in closure['nodes'] if n['status']=='selected'}
    for record in left['roots']:
        if record['scope']['view'] != view: continue
        for key in record['keys']:
            ancestor = key['path'].casefold()
            while ancestor:
                if ancestor in baseline_subtrees: baseline_subtrees[ancestor].append(key)
                ancestor = ancestor.rpartition('\\')[0]
    decisions = []; additions = []; changes = []; already = 0; routing_added = []
    existing_expected = deepcopy(bundle.get('expected_files',[]))
    expected = {e['target'].casefold():e for e in existing_expected}
    # COM files already live in immutable payload; only fingerprints are propagated.
    for entry in closure['files']:
        target = entry['path']; path = bundle['root']/target
        if not path.resolve().is_relative_to(bundle['paths']['payload'].resolve()): raise ValueError('COM file must be payload')
        if any(path.resolve()==bundle['paths'][n].resolve() or path.resolve().is_relative_to(bundle['paths'][n].resolve()) for n in ('state','logs')):
            raise ValueError('COM file overlaps mutable storage')
        if target.casefold() in expected and expected[target.casefold()]['sha256']!=entry['sha256']:
            raise ValueError('Conflicting expected file fingerprints')
        expected[target.casefold()] = dict(target=target,sha256=entry['sha256'])
    for node in closure['nodes']:
        row = dict(name=node['name'],view=view,root=node.get('root'),decision='review',reason=node['reason'])
        decisions.append(row)
        if node['status'] != 'selected': continue
        root = node['root']; current = [k for k in selected['keys'] if under(k['path'],root)]
        previous = baseline_subtrees[root.casefold()]
        try:
            # Also check the opposite hive: otherwise a user registration may be hidden.
            prefix = next(p for p in PREFIXES if root.casefold().startswith(p.casefold()))
            tail = root[len(prefix):]; present = []
            for p in PREFIXES:
                try: baseline_registry.read(p+tail,view,None)
                except OSError as error:
                    if (getattr(error,'winerror',None) or error.errno) not in (2,3): raise
                else: present.append(p+tail)
            if len(present)>1: raise ValueError('Multiple physical baseline registrations')
        except (ValueError,OSError) as error:
            row['reason'] = str(error); continue
        if signature(current)==signature(previous) and (not present or present[0].casefold()==root.casefold()):
            row.update(decision='exclude',reason='same-physical-subtree-in-baseline')
            continue
        # A baseline registration in the opposite hive cannot be classified by this view alone.
        if present and present[0].casefold()!=root.casefold():
            row['reason']='Baseline registration is in another physical hive'; continue
        row.update(decision='include',reason='physical-subtree-differs' if previous else 'physical-subtree-absent-in-baseline',
                   keys=len(current),values=sum(len(k['values']) for k in current))
        for record in current:
            old = keys.get(record['path'].casefold())
            if old is None: additions.append(record['path'])
            elif signature([old])!=signature([record]): changes.append(record['path'])
            else: already += 1
            # Full subtree ownership must not retain stale template descendants or values.
        for key in list(keys):
            if under(key,root): del keys[key]
        keys.update((k['path'].casefold(),deepcopy(k)) for k in current)
        if not any(under(root,p) for p in owned):
            data['registry']['owned_keys'].append(root); owned.append(root); routing_added.append(root)
        alias = 'HKEY_CLASSES_ROOT\\'+tail
        if not any(under(alias,p) for p in owned):
            data['registry']['owned_keys'].append(alias); owned.append(alias); routing_added.append(alias)
    # Routing/discovery are explicit profile decisions, preserved from the template.
    # Classes remain discoverable only if the existing COM policy enables discovery.
    if sources['config']['sha256']!=digest(config): raise ValueError('Config changed')
    unchanged(sources)
    for entry in expected.values():
        # Prepared files from an input draft may not exist in the source bundle yet.
        copied = next((f['path'] for f in bundle.get('prepared_files',[]) if f['target'].casefold()==entry['target'].casefold()),None)
        if digest(Path(copied) if copied else bundle['root']/entry['target'])!=entry['sha256']:
            raise ValueError('Payload or prepared file changed during COM draft creation')
    output.mkdir(parents=True); (output/'resources').mkdir()
    marker = output/'INCOMPLETE'; marker.write_text('COM draft creation in progress',encoding='utf-8')
    prepared = {}
    for name, raw, relative in (('snapshot',write_reg(dict(keys=list(keys.values()))),'resources/base.reg'),
                                ('path_rules',bundle['paths']['path_rules'].read_bytes(),'resources/paths.json')):
        path=output/relative;path.write_bytes(raw);prepared[name]=dict(path=relative,sha256=digest(path))
    prepared['files']=[]; prepared['expected_files']=list(expected.values())
    for index,item in enumerate(bundle.get('prepared_files',[])):
        relative='resources/files/'+str(index);path=output/relative;path.parent.mkdir(exist_ok=True)
        shutil.copy2(item['path'],path)
        if digest(path)!=item['sha256']:raise ValueError('Prepared file copy changed')
        prepared['files'].append(dict(path=relative,target=item['target'],sha256=item['sha256']))
    raw = dumps_config(data).encode('utf-8'); (output/'ntbox.toml').write_bytes(raw)
    report = dict(format='ntbox-profile-from-com',version=1,architecture=arch,sources=sources,
        baseline_cleanliness='user-supplied-not-detected',decisions=decisions,
        summary=dict(Counter(r['decision'] for r in decisions)),routing_added=routing_added,
        template_keys_added=additions,template_keys_replaced=changes,template_keys_equal=already,
        source_registry_retained=True,source_policy_retained=True,all_policy_automatic=False,
        input_draft_preserved=draft is not None,active_profile_changed=False,application_tested=False,
        limitations=['Additive template; excluded/review resources already present are retained.',
                    'Included COM subtrees replace their template counterparts completely.',
                    'Baseline cleanliness is supplied by the user, not detected.',
                    'COM activation policy and native-import limitations are unchanged.'])
    save(output/'com-closure.json',closure);save(output/'profile-com.json',report)
    metadata = dict(format='ntbox-studio-draft',version=1,source_config=str(config),
        source_sha256=sources['config']['sha256'],draft_sha256=hashlib.sha256(raw).hexdigest(),
        created_utc=datetime.now(timezone.utc).isoformat(),architecture=arch,
        active_profile_changed=False,prepared_resources=prepared,resource_sources=sources)
    save(output/'draft.json',metadata);unchanged(sources);marker.unlink()
    return dict(draft=str(output/'ntbox.toml'),output=str(output),summary=report['summary'],
        all_policy_automatic=False,active_profile_changed=False,
        artifacts=[str(output/n) for n in ('profile-com.json','com-closure.json','ntbox.toml')])
