"""Resolve captured CLR registrations by assembly identity, entirely from payload.

The preparation helper reads metadata only. No application code, host registry,
GAC probing, basename substitution or runtime installation is involved.
"""
import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit
from ntbox.bundle import local
from ntbox.com_plan import managed_pe
from ntbox.paths import classify
from ntbox.workspace import artifact

HELPER = artifact('metadata')
# Explicit Framework contract, not an arbitrary Microsoft-token fallback.
FRAMEWORK = {
    **{name.casefold(): 'b77a5c561934e089' for name in
       ('mscorlib', 'System', 'System.Data', 'System.Xml', 'System.Core',
        'System.Runtime.Remoting', 'System.Windows.Forms',
        'System.Transactions', 'System.Numerics')},
    **{name.casefold(): 'b03f5f7f11d50a3a' for name in
       ('Microsoft.VisualC', 'Microsoft.VisualBasic', 'System.Drawing', 'System.Runtime.Serialization.Formatters.Soap')},
}


def identity(value):
    parts = [p.strip() for p in value.split(',')]
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.`-]*', parts[0]):
        raise ValueError('Invalid assembly name')
    fields = {}
    for part in parts[1:]:
        key, sep, text = part.partition('=')
        if not sep or key.casefold() in fields: raise ValueError('Invalid assembly identity')
        fields[key.casefold()] = text
    if set(fields) != {'version', 'culture', 'publickeytoken'}:
        raise ValueError('Expected full assembly identity')
    version = fields['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+\.\d+', version) or any(int(p) > 65535 for p in version.split('.')):
        raise ValueError('Invalid assembly version')
    token = fields['publickeytoken'].lower()
    if token != 'null' and not re.fullmatch('[0-9a-f]{16}', token): raise ValueError('Invalid assembly token')
    if fields['culture'].casefold() != 'neutral': raise ValueError('Satellite assemblies require explicit policy')
    return parts[0].casefold(), version, 'neutral', token


def read_metadata(paths, mode, helper=HELPER):
    if not helper.is_file(): raise ValueError('Build metadata reader first: python scripts/build_metadata.py')
    names = [str(Path(p).resolve()) for p in paths]
    if any(any(c in p for c in '\r\n\0') for p in names): raise ValueError('Invalid metadata path')
    process = subprocess.run([str(helper), mode], input='\n'.join(names) + '\n',
        capture_output=True, encoding='utf-8', timeout=180, check=True,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    result = {name: dict(references=[]) for name in names}
    for line in process.stdout.splitlines():
        parts = line.split('\t')
        if len(parts) not in (3, 4): raise ValueError('Invalid metadata reader output')
        kind = parts[0]
        values = [base64.b64decode(p, validate=True).decode('utf-8') for p in parts[1:]]
        if values[0] not in result: raise ValueError('Unexpected metadata path')
        item = result[values[0]]
        if kind == 'A':
            if 'identity' in item: raise ValueError('Duplicate metadata identity')
            item['identity'] = values[1]
            if len(values) == 3: item['runtime'] = values[2]
        elif kind == 'R': item['references'].append(values[1])
        elif kind == 'E': item['error'] = values[1]
        else: raise ValueError('Invalid metadata reader record')
    if any(not ('identity' in item or 'error' in item) for item in result.values()):
        raise ValueError('Incomplete metadata reader output')
    return result


class Resolver:
    def __init__(self, bundle, arch, available, reader=read_metadata):
        self.bundle, self.arch, self.available, self.reader = bundle, arch, available, reader
        self.index = None
        self.inspections = {}
        self.hashes = {}
        self.report = dict(framework_contract=FRAMEWORK, assemblies=[], metadata_errors=[], resolutions=[])
        if HELPER.is_file():
            self.report['metadata_reader_sha256'] = hashlib.sha256(HELPER.read_bytes()).hexdigest()

    def digest(self, relative):
        if relative not in self.hashes:
            with local(self.bundle['root'], relative).open('rb') as stream:
                self.hashes[relative] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return self.hashes[relative]

    def prepare(self):
        if self.index is not None: return
        index = {}
        paths = [local(self.bundle['root'], p) for p in self.available.values()
                 if Path(p).suffix.casefold() in ('.dll', '.exe')]
        for path, item in self.reader(paths, 'index').items():
            relative = Path(path).relative_to(self.bundle['root']).as_posix()
            if 'error' in item:
                self.report['metadata_errors'].append(dict(path=relative, error=item['error']))
                continue
            try: key = identity(item['identity'])
            except ValueError as error:
                self.report['metadata_errors'].append(dict(path=relative, error=str(error))); continue
            index.setdefault(key, []).append(relative)
            self.report['assemblies'].append(dict(path=relative, identity=item['identity']))
        self.index = index

    def select(self, key, preferred=None):
        self.prepare()
        matches = self.index.get(key, [])
        if preferred is not None:
            if preferred not in matches: raise ValueError('CodeBase assembly identity mismatch')
            return preferred
        if not matches: raise ValueError('Missing payload assembly: ' + ', '.join(key))
        hashes = {self.digest(p) for p in matches}
        if len(hashes) != 1: raise ValueError('Ambiguous payload assembly identity: ' + ', '.join(key))
        return sorted(matches, key=str.casefold)[0]

    def inspect(self, relative):
        if relative not in self.inspections:
            path = local(self.bundle['root'], relative)
            item = self.reader([path], 'inspect')[str(path)]
            if 'error' in item: raise ValueError(item['error'])
            self.inspections[relative] = item
        return self.inspections[relative]

    def resolve(self, values, read_text):
        if read_text(values.get('')).casefold() not in ('mscoree.dll', 'mscoree'):
            raise ValueError('Managed registration does not use CLR loader')
        assembly = read_text(values.get('assembly')); key = identity(assembly)
        class_name = read_text(values.get('class'))
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.+`-]*', class_name): raise ValueError('Invalid managed class name')
        runtime = read_text(values.get('runtimeversion'))
        if runtime not in ('v1.0.3705', 'v1.1.4322', 'v2.0.50727', 'v4.0.30319'):
            raise ValueError('Unsupported managed runtime')
        preferred = None
        if 'codebase' in values:
            original = read_text(values['codebase']); url = urlsplit(original)
            if url.scheme.lower() != 'file' or url.netloc or url.query or url.fragment:
                raise ValueError('Only local file CodeBase is supported')
            path = unquote(url.path)
            if re.match(r'^/[a-z]:/', path, re.I): path = path[1:]
            policy = json.loads(self.bundle['paths']['path_rules'].read_bytes())
            mapped = classify(path, policy, self.available)
            if mapped['status'] != 'mapped': raise ValueError('CodeBase is not explicitly mapped into payload')
            binding = mapped['binding']
            if binding['before'] or binding['after']: raise ValueError('CodeBase must be a plain file path')
            preferred = binding['relative']
        server = self.select(key, preferred)
        managed_pe(local(self.bundle['root'], server), self.arch)
        metadata = self.inspect(server)
        if identity(metadata['identity']) != key or metadata['runtime'] != runtime:
            raise ValueError('Registry and assembly metadata disagree')
        queue = [server]; visited = set(); edges = []; hosts = []; identities = {}
        while queue:
            parent = queue.pop(0)
            if parent in visited: continue
            visited.add(parent)
            item = self.inspect(parent)
            parent_key = identity(item['identity'])
            previous = identities.setdefault(parent_key, parent)
            if self.digest(previous) != self.digest(parent): raise ValueError('Conflicting dependency identities')
            managed_pe(local(self.bundle['root'], parent), self.arch, allow_mixed=parent != server)
            for reference in item['references']:
                dep = identity(reference)
                if FRAMEWORK.get(dep[0]) == dep[3]:
                    hosts.append(dict(parent=parent, identity=reference, reason='framework-contract')); continue
                dependency = self.select(dep)
                edges.append(dict(parent=parent, identity=reference, path=dependency, sha256=self.digest(dependency)))
                queue.append(dependency)
            if len(visited) > 33: raise ValueError('Managed dependency limit exceeded')
        managed = dict(assembly_name=assembly.split(',')[0].strip(), assembly_version=key[1],
                       class_name=class_name, runtime_version=runtime, dependencies=sorted(visited - {server}, key=str.casefold))
        if key[3] != 'null': managed['public_key_token'] = key[3]
        self.report['resolutions'].append(dict(server=server, identity=assembly, class_name=class_name,
            sha256=self.digest(server), dependencies=edges, host_framework=hosts))
        return server, managed
