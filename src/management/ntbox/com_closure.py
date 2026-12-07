"""Expand observed COM roots offline; physical identity and file ownership stay explicit."""
from collections import Counter, deque
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid

from ntbox.bundle import load
from ntbox.capture_export import checked_inventory, digest, under, write_reg
from ntbox.com_registry import text, native_machine
from ntbox.installation_resources import Bindings
from ntbox.managed_registry import Resolver
from ntbox.paths import classify
from ntbox.pipeline_audit import CLSID, trace_classes
from ntbox.registry_snapshot import SnapshotRegistry, extract_view
from ntbox.workspace import require_external


PREFIXES = ('HKEY_CURRENT_USER\\Software\\Classes\\',
            'HKEY_LOCAL_MACHINE\\Software\\Classes\\')
GUID = re.compile(r'\{[0-9a-f-]{36}\}', re.I)


def guid(value):
    if not GUID.fullmatch(value): raise ValueError('Expected COM GUID')
    return '{' + str(uuid.UUID(value)) + '}'


def expand(bundle, inventory, snapshot, arch, *, correlation=None):
    if arch not in ('x86', 'x64'): raise ValueError('Explicit architecture required')
    registry = SnapshotRegistry(snapshot)  # validates completeness and physical identities
    view = 32 if arch == 'x86' else 64
    current = extract_view(snapshot, view)
    keys = {k['path'].casefold(): k for k in current['keys']}
    policy = json.loads(bundle['paths']['path_rules'].read_bytes())
    bindings = Bindings(bundle, policy)
    resolver = Resolver(bundle, arch, bindings.available)
    queue = deque(); seeds = []; seen = set(); nodes = []; edges = []; selected = {}; files = {}

    def enqueue(name, reason, parent=None):
        edges.append(dict(parent=parent, target=name, reason=reason))
        queue.append(name)

    for i, resource in enumerate(inventory['resources']):
        if not resource.get('observed_successfully'): continue
        name = None
        if resource['kind'] == 'com': name = 'CLSID\\' + guid(resource['clsid'])
        elif resource['kind'] == 'registry' and resource.get('view') == view:
            match = CLSID.search(resource.get('key') or '')
            if match: name = 'CLSID\\' + guid(match[1])
        if name:
            seeds.append(dict(resource=i, target=name, evidence='capture'))
            enqueue(name, 'observed-capture-resource')
    if correlation:
        for row in correlation['successful_known_classes']:
            name = 'CLSID\\' + guid(row['clsid'])
            seeds.append(dict(target=name, evidence='separate-procmon-recording', successful_reads=row['successful_reads']))
            enqueue(name, 'observed-external-registry-read')

    def values(key): return {v['name'].casefold(): v for v in key['values']}

    def linked(node, suffix, category, parent):
        key = keys.get((node['root'] + '\\' + suffix).casefold())
        if key and '' in values(key):
            value = text(values(key)[''])
            if category in ('CLSID', 'TypeLib', 'AppID'): value = guid(value)
            elif not value or any(c in value for c in '\\/:\0'): raise ValueError('Invalid ProgID link')
            enqueue(category + '\\' + value, suffix, parent)

    def file_proof(original, native=False):
        mapped = classify(original, policy, bindings.available)
        if mapped['status'] != 'mapped': raise ValueError('File requires review: ' + mapped.get('reason', mapped['status']))
        binding = mapped['binding']; relative = binding['relative']
        if binding['before'] not in ('', '"') or binding['after'] not in ('', '"'):
            raise ValueError('Server arguments require review')
        if native and native_machine(bundle['root']/relative) != (0x14c if view == 32 else 0x8664):
            raise ValueError('Server architecture differs from explicit view')
        return relative

    while queue:
        name = queue.popleft(); folded = name.casefold()
        if folded in seen: continue
        seen.add(folded)
        node = dict(name=name, view=view, status='review'); nodes.append(node)
        try:
            # Both physical hives must cover the root. A missing scope is not absence.
            candidates = []
            for prefix in PREFIXES:
                path = prefix + (name.split('\\',1)[1] if name.casefold().startswith('progid\\') else name)
                try: registry.read(path, view, None)
                except OSError as error:
                    if (getattr(error, 'winerror', None) or error.errno) not in (2, 3): raise
                else: candidates.append(path)
            if len(candidates) != 1:
                raise ValueError('Multiple physical registrations' if candidates else 'Registration absent from saved scopes')
            root = keys[candidates[0].casefold()]['path']; node['root'] = root
            subtree = [k for k in current['keys'] if under(k['path'], root)]
            category = name.split('\\')[0].casefold(); proven = []
            if category == 'clsid':
                server_key = keys.get((root+'\\InprocServer32').casefold())
                redirect = keys.get((root+'\\TreatAs').casefold())
                if redirect:
                    linked(node, 'TreatAs', 'CLSID', name)
                    # The redirect does not prove ownership of the original registration.
                    raise ValueError('TreatAs redirect expanded; original ownership requires review')
                if server_key is None: raise ValueError('No supported in-process server; local servers require review')
                data = values(server_key)
                if any(k in data for k in ('assembly','class','runtimeversion')):
                    server, managed = resolver.resolve(data, text)
                    proven = [server] + managed['dependencies']; node['managed'] = managed
                else: proven = [file_proof(text(data.get('')), native=True)]
                for suffix, kind in (('TypeLib','TypeLib'),('ProgID','ProgID'),('VersionIndependentProgID','ProgID')):
                    linked(node, suffix, kind, name)
                appid = values(keys[root.casefold()]).get('appid')
                if appid: enqueue('AppID\\'+guid(text(appid)), 'AppID', name)
            elif category == 'typelib':
                platform = 'win32' if view == 32 else 'win64'
                servers = [k for k in subtree if k['path'].rsplit('\\',1)[-1].casefold() == platform]
                if not servers: raise ValueError('No TypeLib file for explicit view')
                proven = [file_proof(text(values(k).get(''))) for k in servers]
                # Reverse links are evidence only from physical saved registrations.
                for key in current['keys']:
                    if '\\interface\\' not in key['path'].casefold() or not key['path'].casefold().endswith('\\typelib'): continue
                    try: target = text(values(key).get('')).casefold()
                    except (ValueError, UnicodeError): continue
                    if target == name.split('\\')[1].casefold():
                        iid = key['path'].split('\\')[-2]
                        enqueue('Interface\\'+guid(iid), 'interface-of-TypeLib', name)
            elif category == 'interface':
                linked(node, 'ProxyStubClsid32', 'CLSID', name)
                linked(node, 'TypeLib', 'TypeLib', name)
            elif category == 'progid':
                linked(node, 'CLSID', 'CLSID', name)
                linked(node, 'CurVer', 'ProgID', name)
            elif category == 'appid':
                if any(k in values(keys[root.casefold()]) for k in ('localservice','dllsurrogate','remoteservername')):
                    raise ValueError('Service/surrogate activation requires review')
            else: raise ValueError('Unsupported COM registration category')
            for relative in proven:
                files[relative] = dict(path=relative, bytes=(bundle['root']/relative).stat().st_size,
                                      sha256=digest(bundle['root']/relative))
            selected.update((k['path'].casefold(), k) for k in subtree)
            node.update(status='selected', files=proven, reason='observed-or-linked-registration-with-explicit-payload-policy')
        except (ValueError, UnicodeError, OSError, KeyError) as error:
            node['reason'] = str(error)
    report = dict(format='ntbox-com-resource-closure', version=1, architecture=arch, view=view,
        created_utc=datetime.now(timezone.utc).isoformat(), snapshot_label=snapshot['label'],
        snapshot_taken_utc=snapshot['taken_utc'],
        seeds=seeds, nodes=nodes, edges=edges, files=[files[k] for k in sorted(files)],
        summary=dict(Counter(n['status'] for n in nodes)), correlation=correlation,
        physical_hives_preserved=True, HKCR_data_synthesized=False, host_registry_read=False,
        active_profile_changed=False, registration_closure_resolved=bool(nodes) and all(n['status']=='selected' for n in nodes),
        limits=['explicit-single-view', 'dual-hive-registration-needs-review', 'native-imports-not-expanded',
                'local-server-and-service-activation-needs-review', 'saved-snapshot-not-trace-time',
                'additive-resource-candidate-not-a-profile-or-export-archive'])
    return dict(current, keys=[selected[k] for k in sorted(selected)], selection='observed-COM-closure'), report


def collect(config, inventory, snapshot, arch, *, trace=None, pids=None, bundle=None):
    """Recompute from evidence, rather than trusting an editable closure report."""
    if (trace is None) != (not pids): raise ValueError('--trace and --pids must be provided together')
    sources = {}
    for role, path in (('config',config), ('inventory',inventory), ('snapshot',snapshot)):
        path = Path(path).resolve(); sources[role] = dict(path=str(path), sha256=digest(path))
    inv, inv_hash = checked_inventory(Path(inventory))
    if inv_hash != sources['inventory']['sha256']: raise ValueError('Inventory changed')
    saved = json.loads(Path(snapshot).read_bytes()); bundle = bundle if bundle is not None else load(config)
    policy = bundle['paths']['path_rules']; sources['path_rules'] = dict(path=str(policy), sha256=digest(policy))
    correlation = None
    if trace is not None:
        known = {}
        for record in saved['roots']:
            for key in record['keys']:
                match = CLSID.search(key['path'])
                if match: known[match[1].casefold()] = None
        capture = {r['clsid'].casefold() for r in inv['resources'] if r['kind']=='com' and r['observed_successfully']}
        correlation = trace_classes(trace, set(pids), known, capture)
        sources['trace'] = correlation['source']
    selected, report = expand(bundle, inv, saved, arch, correlation=correlation)
    report['sources'] = sources
    for entry in sources.values():
        if digest(Path(entry['path'])) != entry['sha256']: raise ValueError('COM closure source changed')
    for entry in report['files']:
        if digest(bundle['root']/entry['path']) != entry['sha256']: raise ValueError('COM payload changed')
    return bundle, selected, report


def run(config, inventory, snapshot, output, arch, *, trace=None, pids=None):
    output = require_external(output)
    if output.exists(): raise ValueError('Output exists; refusing overwrite')
    bundle, selected, report = collect(config, inventory, snapshot, arch, trace=trace, pids=pids)
    output.mkdir(parents=True)
    marker = output/'INCOMPLETE'; marker.write_text('Writing COM closure resources', encoding='utf-8')
    for name, data in (('registry.json',selected), ('report.json',report)):
        (output/name).write_text(json.dumps(data, ensure_ascii=True, indent=2)+'\n', encoding='utf-8')
    (output/'registry.reg').write_bytes(write_reg(selected)); marker.unlink()
    return dict(output=str(output), artifacts=[str(output/name) for name in ('report.json','registry.json','registry.reg')],
                summary=report['summary'], files=len(report['files']), keys=len(selected['keys']),
                registration_closure_resolved=report['registration_closure_resolved'], active_profile_changed=False)
