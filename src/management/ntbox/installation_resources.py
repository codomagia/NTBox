"""Select application resources from a full physical snapshot, not just its delta.

Explicit path policy or file-byte identity proves ownership. Unchanged resources
are retained with evidence; no host writes and no synthetic HKCR data.
"""
from copy import deepcopy
import hashlib
import ntpath
from pathlib import Path
import re
from urllib.parse import urlsplit, unquote
from ntbox.com_registry import SERVER_KEY, text, native_machine
from ntbox.com_plan import managed_pe
from ntbox.managed_registry import Resolver, identity
from ntbox.paths import classify, split_path
from ntbox.registry_ownership import CLASS_KEY
from ntbox.registry_snapshot import extract_view


def under(path, roots):
    current = path.casefold()
    while current:
        if current in roots: return True
        current = current.rpartition('\\')[0]
    return False


def file_uri(value):
    uri = urlsplit(value)
    if uri.scheme.casefold() != 'file' or uri.netloc or uri.query or uri.fragment:
        raise ValueError('Expected local file CodeBase')
    path = unquote(uri.path)
    return path[1:] if re.match(r'^/[a-z]:/', path, re.I) else path


class Bindings:
    def __init__(self, bundle, policy):
        self.root, self.payload = bundle['root'], bundle['paths']['payload']
        self.policy = deepcopy(policy); self.available = {}; self.sizes = {}; self.hashes = {}
        self.cache = {}; self.evidence = []
        for path in self.payload.rglob('*'):
            if path.is_symlink() or getattr(path.stat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('Linked payload resources are not supported')
            if not path.resolve().is_relative_to(self.payload.resolve()): raise ValueError('Payload escapes bundle')
            if path.is_file():
                name = path.relative_to(self.root).as_posix()
                if name.casefold() in self.available: raise ValueError('Ambiguous payload case')
                self.available[name.casefold()] = name
                self.sizes.setdefault(path.stat().st_size, []).append(name)

    def digest(self, path):
        key = str(path.resolve())
        if key not in self.hashes:
            with path.open('rb') as stream: self.hashes[key] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return self.hashes[key]

    def bind(self, original):
        if original in self.cache: return self.cache[original]
        mapped = classify(original, self.policy, self.available)
        if mapped['status'] == 'mapped':
            self.cache[original] = mapped
            return mapped
        if mapped['status'] == 'host':
            self.cache[original] = mapped
            return mapped  # Windows ownership needs explicit policy, not a duplicate DLL.
        result = mapped
        parts = split_path(original)
        if parts and '\0' not in original and not original.casefold().startswith('file:'):
            before, name, after = parts
            source = Path(name)
            # A basename is only a search accelerator; byte identity is mandatory.
            if ntpath.isabs(name) and '..' not in name.replace('/', '\\').split('\\') and source.is_file():
                if source.is_symlink() or getattr(source.stat(), 'st_file_attributes', 0) & 0x400:
                    raise ValueError('Linked source resource is not supported')
                digest = self.digest(source)
                matches = [p for p in self.sizes.get(source.stat().st_size, []) if self.digest(self.root/p) == digest]
                if matches:
                    def affinity(relative):
                        a = name.replace('\\','/').casefold().split('/'); b = relative.casefold().split('/')
                        shared = 0
                        for left, right in zip(reversed(a), reversed(b)):
                            if left != right: break
                            shared += 1
                        return -shared, relative.casefold()
                    relative = sorted(matches, key=affinity)[0]
                    self.policy['prefixes'].append(dict(source=name,target=relative))
                    result = dict(status='mapped', binding=dict(relative=relative,before=before,after=after))
                    self.evidence.append(dict(source=name,target=relative,sha256=digest,
                        identical_payload_copies=sorted(matches),reason='source-file-sha256-equals-payload'))
        self.cache[original] = result
        return result


def select(snapshot, bundle, policy, view=32, before=None):
    current = extract_view(snapshot, view)
    old = extract_view(before, view) if before is not None else None
    previous = {k['path'].casefold(): k for k in old['keys']} if old else {}
    bindings = Bindings(bundle, policy)
    resolver = Resolver(bundle, 'x86' if view == 32 else 'x64', bindings.available)
    roots = {}; rejected = []
    def choose(root, reason, **evidence):
        roots.setdefault(root.casefold(), dict(root=root,reason=reason,**evidence))
    # Ordinary app namespaces remain explicit input, never guessed from a vendor name.
    for root in bundle['config']['registry']['owned_keys']:
        if root.casefold().startswith(('hkey_local_machine\\','hkey_current_user\\')):
            choose(root, 'configured-application-namespace')
    types = set(); classes = set(); records = []
    for key in current['keys']:
        match = CLASS_KEY.fullmatch(key['path'])
        if not match: continue
        if match[2] and view != 32: continue
        tail = match[5] or ''
        root = key['path'][:-len(tail)-1] if tail else key['path']
        records.append((key,match,root))
        values = {v['name'].casefold():v for v in key['values']}
        is_server = match[3].casefold() == 'clsid' and tail.casefold() == 'inprocserver32'
        is_type = match[3].casefold() == 'typelib' and tail.rsplit('\\',1)[-1].casefold() == ('win32' if view==32 else 'win64')
        if not (is_server or is_type): continue
        try:
            server = text(values.get(''))
            if is_server and any(name in values for name in ('assembly','class','runtimeversion')):
                if server.casefold() not in ('mscoree.dll','mscoree'): raise ValueError('Unexpected CLR loader')
                preferred = None
                if 'codebase' in values:
                    mapped = bindings.bind(file_uri(text(values['codebase'])))
                    if mapped['status'] != 'mapped': raise ValueError('CodeBase not mapped')
                    preferred = mapped['binding']['relative']
                relative = resolver.select(identity(text(values.get('assembly'))), preferred)
                managed_pe(bundle['root']/relative, 'x86' if view==32 else 'x64')
                proof = dict(relative=relative,assembly=text(values['assembly']),reason='payload-assembly-identity')
            else:
                mapped = bindings.bind(server)
                if mapped['status'] != 'mapped': raise ValueError(mapped['reason'])
                relative = mapped['binding']['relative']
                if is_server:
                    if mapped['binding']['before'] not in ('','"') or mapped['binding']['after'] not in ('','"'):
                        raise ValueError('Server contains arguments')
                    if native_machine(bundle['root']/relative) != (0x14c if view==32 else 0x8664):
                        raise ValueError('Other architecture')
                proof = dict(relative=relative,original=server,reason='mapped-payload-file')
            choose(root, proof.pop('reason'), key=key['path'], **proof)
            (classes if is_server else types).add(match[4].casefold())
        except (ValueError, UnicodeError, OSError) as error:
            rejected.append(dict(key=key['path'],reason=str(error)))
    for key, match, root in records:
        tail = (match[5] or '').casefold()
        if match[3].casefold() != 'interface' or tail not in ('typelib','proxystubclsid32'): continue
        for value in key['values']:
            if value['name']: continue
            try: target = text(value).casefold()
            except (ValueError,UnicodeError): continue
            if target in (types if tail=='typelib' else classes):
                choose(root,'interface-of-local-COM',key=key['path'],reference=target)
    # ProgID is chosen only by an actual captured CLSID link or class registration.
    progids = set()
    for key, match, root in records:
        if match[3].casefold()=='clsid' and match[4].casefold() in classes and (match[5] or '').casefold() in ('progid','versionindependentprogid'):
            for value in key['values']:
                if not value['name']:
                    try: progids.add(text(value).casefold())
                    except (ValueError,UnicodeError): pass
    for key in current['keys']:
        for prefix in ('HKEY_LOCAL_MACHINE\\Software\\Classes\\','HKEY_CURRENT_USER\\Software\\Classes\\'):
            if not key['path'].casefold().startswith(prefix.casefold()): continue
            tail = key['path'][len(prefix):]
            if tail.casefold().startswith('wow6432node\\'): prefix += tail[:12];tail=tail[12:]
            name = tail.split('\\')[0]
            if name.casefold() in progids: choose(prefix+name,'progid-of-local-class')
    folded = set(roots)
    keys = [key for key in current['keys'] if under(key['path'],folded)]
    unchanged = sum(previous.get(key['path'].casefold())==key for key in keys) if old else None
    selected = dict(format='ntbox-registry-snapshot',version=1,view=view,keys=keys,
        physical_hives_preserved=True,selection='application-file-and-identity-evidence',source_label=snapshot['label'])
    routing = {key:item['root'] for key,item in roots.items()}
    for item in roots.values():
        for prefix in ('HKEY_LOCAL_MACHINE\\Software\\Classes\\','HKEY_CURRENT_USER\\Software\\Classes\\'):
            if item['root'].casefold().startswith(prefix.casefold()):
                alias='HKEY_CLASSES_ROOT\\'+item['root'][len(prefix):]
                routing[alias.casefold()]=alias
    report = dict(format='ntbox-installation-selection',version=1,view=view,
        source_label=snapshot['label'],source_complete=snapshot['complete'],clean_baseline=False,
        keys=len(keys),unchanged_keys=unchanged,selected_CLSIDs=len(classes),selected_TypeLibs=len(types),
        roots=[roots[k] for k in sorted(roots)],owned_roots=[item['root'] for item in roots.values()
            if item['reason']=='configured-application-namespace']+[routing[k] for k in sorted(routing)
            if roots.get(k,{}).get('reason')!='configured-application-namespace'],
        file_identity_bindings=bindings.evidence,rejected=rejected,legacy_registry_used=False,
        HKCR_data_synthesized=False,ordinary_namespaces_from_configuration=True)
    return selected, bindings.policy, report
