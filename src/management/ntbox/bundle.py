"""Standalone bundle configuration. Validation never starts the application."""
import ntpath
import re
import uuid
from pathlib import Path
import tomllib


def local(root, value):
    if not isinstance(value, str) or not value or ntpath.splitdrive(value)[0] or value.startswith(('\\', '/')):
        raise ValueError('Expected nonempty bundle-relative path')
    parts = value.replace('\\', '/').split('/')
    if '..' in parts or any(':' in p for p in parts):
        raise ValueError('Path escapes bundle or contains stream syntax')
    path = root.joinpath(*parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Resolved path escapes bundle')
    return path


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or set(required) - obj.keys() or obj.keys() - set(required) - set(optional):
        raise ValueError(f'Expected fields {required}; optional {optional}')


def load(config, check_files=True):
    config = Path(config).resolve()
    root = config.parent
    data = tomllib.loads(config.read_text(encoding='utf-8'))
    fields(data, ('version', 'application', 'storage', 'registry'), ('redirects', 'diagnostics', 'com', 'processes', 'credentials', 'state_access'))
    credentials = data.get('credentials', {})
    fields(credentials, (), ('targets',))
    targets = credentials.get('targets', [])
    if not isinstance(targets, list) or len(targets) > 32:
        raise ValueError('credentials.targets must contain at most 32 names')
    seen_targets = set()
    for target in targets:
        if not isinstance(target, str) or not target or '\0' in target or len(target.encode('utf-16-le')) >= 256:
            raise ValueError('Credential target must fit in 127 UTF-16 characters')
        if target.casefold() in seen_targets:
            raise ValueError('Duplicate credential target')
        seen_targets.add(target.casefold())
    com=data.get('com',{})
    fields(com,(),('classes','registry_discovery','managed_registry_discovery'))
    if type(com.get('registry_discovery',False)) is not bool:
        raise ValueError('com.registry_discovery must be boolean')
    if type(com.get('managed_registry_discovery',False)) is not bool:
        raise ValueError('com.managed_registry_discovery must be boolean')
    if com.get('managed_registry_discovery',False) and not com.get('registry_discovery',False):
        raise ValueError('Managed discovery requires registry_discovery')
    classes=com.get('classes',[])
    if not isinstance(classes,list) or len(classes)>1024:
        raise ValueError('com.classes must contain at most 1024 classes')
    clsids=set()
    for entry in classes:
        fields(entry,('clsid','server','threading_model'),('managed',))
        if not isinstance(entry['clsid'],str): raise ValueError('CLSID string required')
        try: clsid=uuid.UUID(entry['clsid'])
        except ValueError: raise ValueError('Invalid COM CLSID') from None
        if clsid in clsids: raise ValueError('Duplicate COM CLSID')
        clsids.add(clsid)
        if entry['threading_model'] not in ('Apartment','Free','Both','Neutral'):
            raise ValueError('Explicit COM threading model required')
        server=local(root,entry['server'])
        if check_files and data.get('application',{}).get('mode')!='capture' and not server.is_file(): raise ValueError('Missing COM server')
        if 'managed' in entry:
            managed=entry['managed']
            fields(managed,('assembly_name','assembly_version','class_name','runtime_version'),('public_key_token','dependencies'))
            for name in ('assembly_name','class_name'):
                if not isinstance(managed[name],str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.+`-]*',managed[name]):
                    raise ValueError('Invalid managed '+name)
            version=managed['assembly_version']
            if not isinstance(version,str) or not re.fullmatch(r'\d+\.\d+\.\d+\.\d+',version) or any(int(p)>65535 for p in version.split('.')):
                raise ValueError('Invalid managed assembly version')
            if managed['runtime_version'] not in ('v1.0.3705','v1.1.4322','v2.0.50727','v4.0.30319'):
                raise ValueError('Unsupported .NET Framework runtime version')
            token=managed.get('public_key_token')
            if token is not None and (not isinstance(token,str) or not re.fullmatch('[0-9a-fA-F]{16}',token)):
                raise ValueError('Invalid managed public key token')
            dependencies=managed.get('dependencies',[])
            if not isinstance(dependencies,list) or len(dependencies)>32:
                raise ValueError('At most 32 managed dependencies required')
            for dependency in dependencies:
                path=local(root,dependency)
                if check_files and data.get('application',{}).get('mode')!='capture' and not path.is_file():
                    raise ValueError('Missing managed dependency')
    diagnostics=data.get('diagnostics',{})
    fields(diagnostics,(),('file_trace','file_trace_max_bytes','registry_trace','registry_trace_max_bytes'))
    for kind in ('file','registry'):
        if diagnostics.get(kind+'_trace','off') not in ('off','failures','all'):
            raise ValueError('Unsupported '+kind+' trace mode')
        limit=diagnostics.get(kind+'_trace_max_bytes',16*1024*1024)
        if type(limit) is not int or not 1024<=limit<=256*1024*1024:
            raise ValueError('Trace capacity must be between 1024 and 268435456 bytes')
    if type(data['version']) is not int or data['version'] != 1:
        raise ValueError('Unsupported bundle version')
    app, storage, registry = data['application'], data['storage'], data['registry']
    if targets and app.get('mode') == 'capture':
        raise ValueError('Credential storage requires portable mode')
    fields(app, ('id', 'executable', 'working_directory', 'arguments', 'mode', 'children'), ('bootstrap','bootstrap_dll','bootstrap_module','bootstrap_export','instance_policy'))
    if not isinstance(app['id'], str) or not app['id'].strip():
        raise ValueError('Application id required')
    if app['mode'] not in ('portable', 'capture') or app['children'] not in ('inherit', 'none'):
        raise ValueError('Unsupported mode or child policy')
    bootstrap=app.get('bootstrap','launcher')
    if bootstrap not in ('launcher','export-proxy','named-export'):
        raise ValueError('Unsupported bootstrap mode')
    policy = app.get('instance_policy', 'native')
    if policy not in ('native', 'firefox-profile', 'chrome-profile', 'brave-profile'):
        raise ValueError('Unsupported instance policy')
    if policy == 'firefox-profile' and (app['mode'] != 'portable' or
            bootstrap not in ('launcher', 'named-export') or app['arguments'] or
            not isinstance(app['executable'], str) or ntpath.basename(app['executable']).lower() != 'firefox.exe'):
        raise ValueError('firefox-profile requires portable Firefox, launcher or named-export, and empty arguments')
    if policy == 'chrome-profile' and (app['mode'] != 'portable' or
            bootstrap not in ('launcher', 'export-proxy') or app['arguments'] or
            not isinstance(app['executable'], str) or ntpath.basename(app['executable']).lower() != 'chrome.exe' or
            (bootstrap == 'export-proxy' and ntpath.basename(app.get('bootstrap_dll', '')).lower() != 'version.dll')):
        raise ValueError('chrome-profile requires portable Chrome, launcher or VERSION.dll, and empty arguments')
    if policy == 'brave-profile' and (app['mode'] != 'portable' or
            bootstrap != 'launcher' or app['arguments'] or
            not isinstance(app['executable'], str) or ntpath.basename(app['executable']).lower() != 'brave.exe'):
        raise ValueError('brave-profile requires portable Brave, launcher, and empty arguments')
    if bootstrap in ('export-proxy','named-export'):
        if app['mode']!='portable' or app['arguments']:
            raise ValueError('Export proxy requires portable mode and arguments supplied to the original EXE')
        dll=local(root,app.get('bootstrap_dll',''))
        if dll.suffix.lower()!='.dll' or (check_files and not dll.is_file()):
            raise ValueError('Missing bootstrap DLL')
    elif 'bootstrap_dll' in app:
        raise ValueError('bootstrap_dll requires export-proxy')
    if bootstrap=='named-export':
        module=local(root,app.get('bootstrap_module',''))
        if module.suffix.lower()!='.dll' or (check_files and not module.is_file()):
            raise ValueError('Missing bootstrap target module')
        if len(module.relative_to(root).as_posix())>=1024:
            raise ValueError('Bootstrap target path too long')
        if not isinstance(app.get('bootstrap_export'),str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,126}',app['bootstrap_export']):
            raise ValueError('Invalid bootstrap export name')
    elif 'bootstrap_module' in app or 'bootstrap_export' in app:
        raise ValueError('Bootstrap target requires named-export')
    processes=data.get('processes',{})
    fields(processes,(),('restricted_token','prefer_system32'))
    if processes.get('restricted_token','box') not in ('box','host'):
        raise ValueError('processes.restricted_token must be box or host')
    if type(processes.get('prefer_system32',False)) is not bool:
        raise ValueError('processes.prefer_system32 must be boolean')
    if app['mode']=='capture' and (app['children']!='inherit' or processes.get('restricted_token','box')!='box' or processes.get('prefer_system32',False)):
        raise ValueError('Capture currently requires inherited children and default process policy')
    if not isinstance(app['arguments'], list) or not all(isinstance(a, str) and '\0' not in a for a in app['arguments']):
        raise ValueError('arguments must be an array of strings')
    fields(storage, ('payload', 'state', 'logs'))
    fields(registry, ('snapshot', 'path_rules', 'owned_keys'), ('com_metadata',))
    if type(registry.get('com_metadata',False)) is not bool:
        raise ValueError('registry.com_metadata must be boolean')
    if not isinstance(registry['owned_keys'], list):
        raise ValueError('owned_keys must be an array')
    for key in registry['owned_keys']:
        if not isinstance(key, str) or key.split('\\')[0] not in ('HKEY_LOCAL_MACHINE', 'HKEY_CURRENT_USER', 'HKEY_CLASSES_ROOT') or '\\' not in key:
            raise ValueError('Ownership must name a subtree, not an entire hive')
    paths = {name: local(root, value) for name, value in storage.items()}
    paths.update({name: local(root, registry[name]) for name in ('snapshot', 'path_rules')})
    paths['executable'] = local(root, app['executable'])
    paths['working_directory'] = local(root, app['working_directory'])
    if paths['state'] == root or paths['logs'] == root:
        raise ValueError('State/logs must use dedicated directories')
    for mutable in ('state', 'logs'):
        for immutable in ('payload', 'snapshot', 'path_rules', 'executable'):
            a, b = paths[mutable], paths[immutable]
            if immutable == 'payload' and b == root:
                continue
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ValueError('Mutable storage overlaps application resources')
    from ntbox.state_access import access_paths
    access_paths(data, root, paths['state'])
    redirects = data.get('redirects', [])
    if not isinstance(redirects, list):
        raise ValueError('redirects must be an array')
    seen = set()
    for rule in redirects:
        fields(rule, ('source', 'target'))
        from ntbox.file_plan import redirect_source
        folded = redirect_source(rule['source']).casefold()
        if folded in seen:
            raise ValueError('Duplicate redirect source')
        seen.add(folded)
        local(root, rule['target'])
    if check_files:
        for name in (('executable',) if app['mode']=='capture' else ('executable', 'snapshot', 'path_rules')):
            if not paths[name].is_file():
                raise ValueError(f'Missing {name}: {paths[name]}')
        for name in ('working_directory', 'payload'):
            if not paths[name].is_dir():
                raise ValueError(f'Missing {name}: {paths[name]}')
    return {'config': data, 'root': root, 'paths': paths, 'runtime_ready': False}


def initialize(root, executable, app_id, *, mode="portable", project_file=None):
    import json
    if mode not in ("portable","capture"): raise ValueError("Unsupported mode")
    root = Path(root).resolve()
    config = root / 'ntbox.toml'
    if config.exists() or (root / '.ntbox').exists():
        raise ValueError('Bundle configuration already exists; refusing overwrite')
    exe = local(root, executable)
    if not exe.is_file():
        raise ValueError('Application executable does not exist')
    if not isinstance(app_id, str) or not app_id.strip():
        raise ValueError('Application id required')
    from ntbox.project_identity import for_output, write_new
    project_identity = for_output(root, app_id, project_file)
    # JSON quoted strings are compatible here with TOML basic strings.
    quote = lambda s: json.dumps(s, ensure_ascii=False)
    cwd = exe.parent.relative_to(root).as_posix()
    text = f'''version = 1

[application]
id = {quote(app_id)}
executable = {quote(exe.relative_to(root).as_posix())}
working_directory = {quote(cwd)}
arguments = []
mode = {quote(mode)}
children = "inherit"

[storage]
payload = "."
state = ".ntbox/state"
logs = ".ntbox/logs"

[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = []
'''
    # payload '.' is allowed for drop-in layouts; state is a deliberate nested overlay.
    root.mkdir(parents=True, exist_ok=True)
    directory = root / '.ntbox/registry'
    directory.mkdir(parents=True)
    (directory / 'base.reg').write_text('Windows Registry Editor Version 5.00\n', encoding='utf-8')
    (directory / 'paths.json').write_text(json.dumps({'version': 1, 'prefixes': [], 'system_components': {},
        'state_values': [], 'clear_history_keys': []}, indent=2) + '\n', encoding='utf-8')
    config.write_text(text, encoding='utf-8')
    write_new(root / '.ntbox/project.json', project_identity, portable=True)
    return config
