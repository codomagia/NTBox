"""Evidence-first installation wizard. All writes belong to Lab or a fresh output.

Snapshots are sequential observations, not an atomic Windows restore point.
No host rollback, application-specific ownership inference or installer extraction.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import time
import uuid

from ntbox.capture_export import no_reparse, digest, write_reg
from ntbox.project_identity import read as read_identity
from ntbox.registry_snapshot import capture as capture_registry, index as registry_index
from ntbox.workspace import require_external


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, value):
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with temp.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=True, separators=(',', ':'))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def fixed_drives():
    """Local fixed volumes only: no implicit network/removable-media enumeration."""
    import ctypes
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.GetLogicalDriveStringsW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
    api.GetLogicalDriveStringsW.restype = ctypes.c_uint32
    api.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    api.GetDriveTypeW.restype = ctypes.c_uint32
    size = api.GetLogicalDriveStringsW(0, None)
    if not size:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_unicode_buffer(size + 1)
    if not api.GetLogicalDriveStringsW(len(buffer), buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    return [drive for drive in buffer[:size].split('\0') if drive and api.GetDriveTypeW(drive) == 3]


def defaults(expanded=False):
    roots = []
    for name in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramData', 'LOCALAPPDATA', 'APPDATA'):
        value = os.environ.get(name)
        if value and Path(value).is_dir() and value.casefold() not in [x.casefold() for x in roots]:
            roots.append(value)
    scopes = [dict(hive=hive, subkey='Software', view=view)
              for hive in ('HKEY_CURRENT_USER', 'HKEY_LOCAL_MACHINE') for view in (32, 64)]
    scopes.append(dict(hive='HKEY_LOCAL_MACHINE', subkey=r'SYSTEM\CurrentControlSet\Services', view=64))
    tasks = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'System32/Tasks'
    if tasks.is_dir():
        roots.append(str(tasks))
    if expanded:
        roots = fixed_drives()
        scopes = [dict(hive=hive, subkey='', view=view)
                  for hive in ('HKEY_CURRENT_USER', 'HKEY_LOCAL_MACHINE', 'HKEY_USERS') for view in (32, 64)]
    return dict(file_roots=roots, registry_scopes=scopes)


def inside(path, root):
    return path == root or path.is_relative_to(root)


def file_metadata(path, info):
    directory = stat.S_ISDIR(info.st_mode)
    result = dict(path=str(path), directory=directory, attributes=getattr(info, 'st_file_attributes', 0))
    if not directory:
        result.update(bytes=info.st_size, mtime_ns=info.st_mtime_ns,
                      created_ns=getattr(info, 'st_birthtime_ns', info.st_ctime_ns))
    return result


def take_snapshot(scope, exclusions, *, reader=capture_registry, progress=None):
    """Directory metadata only; never open file contents during before/after/runtime."""
    started = time.perf_counter(); files = {}; issues = []
    checkpoint = started; file_count = 0
    if progress is not None:
        progress(dict(phase='files',files=0,seconds=0))
    excluded = [os.path.normpath(str(p)).casefold().rstrip('\\/') for p in exclusions]
    def skip(key):
        return any(key == p or key.startswith(p + os.sep) for p in excluded)
    def add(path, info):
        nonlocal file_count
        key = os.path.normpath(str(path)).casefold()
        if key in files or skip(key):
            return False
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Reparse point not traversed')
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ValueError('Not an ordinary file or directory')
        files[key] = file_metadata(path, info)
        if not files[key]['directory']:
            file_count += 1
        return files[key]['directory']
    pending = []
    for value in scope['file_roots']:
        root = Path(value).absolute()
        if skip(str(root).casefold().rstrip('\\/')):
            continue
        try:
            no_reparse(root)
            if add(root, root.stat()):
                pending.append(str(root))
        except (OSError, ValueError) as error:
            issues.append(dict(path=str(root), error=str(error)))
    while pending:
        path = pending.pop()
        try:
            # Recheck the directory itself before descending, without restatting every ancestor per file.
            info = os.stat(path, follow_symlinks=False)
            if getattr(info, 'st_file_attributes', 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                raise ValueError('Directory became a reparse point')
            with os.scandir(path) as entries:
                for entry in entries:
                    if skip(os.path.normpath(entry.path).casefold()):
                        continue
                    try:
                        if add(entry.path, entry.stat(follow_symlinks=False)):
                            pending.append(entry.path)
                        if progress is not None and time.perf_counter()-checkpoint>=1:
                            progress(dict(phase='files',files=file_count,path=entry.path,seconds=time.perf_counter()-started))
                            checkpoint=time.perf_counter()
                    except (OSError, ValueError) as error:
                        issues.append(dict(path=entry.path, error=str(error)))
        except (OSError, ValueError) as error:
            issues.append(dict(path=path, error=str(error)))
    file_end = time.perf_counter()
    def registry_progress(value):
        if progress is not None:
            progress(dict(value,phase='registry',files=file_count,seconds=time.perf_counter()-started))
    registry_progress({})
    registry = reader(scope['registry_scopes'], 'wizard-' + now(), progress=registry_progress) if reader is capture_registry and progress is not None else reader(scope['registry_scopes'], 'wizard-' + now())
    ended = time.perf_counter()
    return dict(format='ntbox-preparation-snapshot', version=2, taken_utc=now(),
                scope=scope, exclusions=[str(x) for x in exclusions], files=files,
                registry=registry, issues=issues, complete=not issues and registry['complete'],
                file_method='metadata-size-times-attributes', file_content_read=False,
                timings=dict(files_seconds=file_end-started, registry_seconds=ended-file_end, scan_seconds=ended-started),
                consistency='sequential-not-atomic', host_cleanliness='not-inferred')


def file_signature(item):
    return None if item is None else (item['directory'], item.get('bytes'), item.get('mtime_ns'), item.get('created_ns'), item['attributes'])


def collect_file(path, destination, expected):
    """Freeze an explicitly selected file in Lab, with hash and copy verification."""
    no_reparse(path)
    if file_signature(file_metadata(path, path.stat())) != file_signature(expected):
        raise ValueError('Файл изменился после снимка: ' + str(path))
    hasher = hashlib.sha256(); destination.parent.mkdir(parents=True, exist_ok=True)
    with path.open('rb') as src, destination.open('xb') as dst:
        before = os.fstat(src.fileno())
        if file_signature(file_metadata(path, before)) != file_signature(expected):
            raise ValueError('Файл изменился перед сбором: ' + str(path))
        for block in iter(lambda: src.read(1024*1024), b''):
            hasher.update(block); dst.write(block)
        after = os.fstat(src.fileno())
    no_reparse(path)
    if (before.st_ino, before.st_dev) != (path.stat().st_ino, path.stat().st_dev) or file_signature(file_metadata(path, after)) != file_signature(expected) or file_signature(file_metadata(path, path.stat())) != file_signature(expected):
        raise ValueError('Файл изменился при сборе: ' + str(path))
    sha = hasher.hexdigest()
    if digest(destination) != sha:
        raise ValueError('Контрольная сумма копии не совпала: ' + str(path))
    shutil.copystat(path, destination, follow_symlinks=False)
    return dict(source=str(path), snapshot_metadata=expected, sha256=sha, bytes=before.st_size)


def verify_directory_members(path, expected, directories):
    current = take_snapshot(dict(file_roots=[str(path)], registry_scopes=[]), [])
    if current['issues']:
        raise ValueError('Не удалось проверить выбранную папку: ' + str(path))
    actual = {k: file_signature(v) for k, v in current['files'].items() if not v['directory']}
    wanted = {str(Path(v['path'])).casefold(): file_signature(v) for v in expected}
    actual_dirs = {k: file_signature(v) for k,v in current['files'].items() if v['directory']}
    wanted_dirs = {str(Path(v['path'])).casefold(): file_signature(v) for v in directories}
    if actual != wanted or actual_dirs != wanted_dirs:
        raise ValueError('Состав папки изменился после снимка: ' + str(path))


def resource_id(kind, path, view=0):
    return hashlib.sha256((kind + '\0' + path.casefold() + '\0' + str(view)).encode('utf-8')).hexdigest()[:24]


def changed_resources(before, after):
    for snapshot in (before, after):
        if snapshot.get('format') != 'ntbox-preparation-snapshot' or snapshot.get('version') != 2:
            raise ValueError('Нужны снимки текущего формата 2. Создайте новый цикл; прежние материалы сохраняются.')
    if before['scope'] != after['scope'] or before['exclusions'] != after['exclusions']:
        raise ValueError('Snapshot scopes differ')
    rows = []; left, right = before['files'], after['files']
    # A newly created directory is one explicit subtree choice, with a saved manifest.
    new_dirs = sorted((Path(v['path']) for k, v in right.items() if v['directory'] and k not in left), key=lambda p: len(p.parts))
    groups = set()
    def owner(path):
        key = path.casefold()
        while key:
            if key in groups:
                return key
            parent = os.path.dirname(key)
            if parent == key:
                break
            key = parent
        return None
    for path in new_dirs:
        if owner(str(path)) is None:
            groups.add(str(path).casefold())
    grouped_members = {key: [] for key in groups}
    grouped_directories = {key: [] for key in groups}
    for key in right.keys() - left.keys():
        record = right[key]
        parent = owner(record['path'])
        if parent is not None:
            if not record['directory']:
                grouped_members[parent].append(record)
            else:
                grouped_directories[parent].append(record)
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key); current = b or a; path = Path(current['path'])
        if file_signature(a) == file_signature(b):
            continue
        parent = owner(current['path'])
        if parent is not None and key != parent:
            continue
        kind = 'tasks' if '\\system32\\tasks\\' in str(path).casefold() else 'files'
        members = sorted(grouped_members.get(key, []), key=lambda m: m['path'].casefold()) if current['directory'] else ([b] if b else [])
        directories = grouped_directories.get(key, [])
        if current['directory'] and b and key not in groups:
            contents = [v for v in right.values() if inside(Path(v['path']), path)]
            members = [v for v in contents if not v['directory']]
            directories = [v for v in contents if v['directory']]
        rows.append(dict(id=resource_id(kind, str(path)), kind=kind, path=str(path), view=0,
                         action='created' if a is None else 'removed' if b is None else 'modified',
                         before=a, after=b, members=members, directories=directories))
    old_keys, old_values = registry_index(before['registry'])
    new_keys, new_values = registry_index(after['registry'])
    old_by_key = {}; new_by_key = {}
    for (_, key, _), value in old_values.items():
        old_by_key.setdefault((value['view'], key), []).append(value)
    for (_, key, _), value in new_values.items():
        new_by_key.setdefault((value['view'], key), []).append(value)
    for key in sorted(old_keys.keys() | new_keys.keys()):
        a, b = old_by_key.get(key, []), new_by_key.get(key, [])
        if key in old_keys and key in new_keys and a == b:
            continue
        path = new_keys.get(key, old_keys.get(key)); folded = path.casefold()
        kind = 'services' if '\\system\\currentcontrolset\\services' in folded else 'com' if '\\software\\classes\\' in folded else 'registry'
        rows.append(dict(id=resource_id(kind, path, key[0]), kind=kind, path=path, view=key[0],
                         action='created' if key not in old_keys else 'removed' if key not in new_keys else 'modified',
                         before=dict(path=path, values=a) if key in old_keys else None,
                         after=dict(path=path, values=b) if key in new_keys else None, members=[]))
    for row in rows:
        row.update(collect=False, virtualize=False, trace=[], snapshot_action=row['action'], runtime_action=None)
    return rows


def annotate(rows):
    labels = {'created': 'Создано', 'modified': 'Изменено', 'removed': 'Удалено'}
    for row in rows:
        row['snapshots_text'] = labels.get(row['snapshot_action'], '—')
        row['trace_text'] = ' · '.join(row['trace'] + ([labels[row['runtime_action']]] if row['runtime_action'] else [])) or '—'
        row['supported'] = row.get('runtime_after', row['after']) is not None and row['kind'] in ('files', 'registry', 'com')
        if row['kind'] in ('registry', 'com') and (row['path'].startswith('HKEY_USERS') or row['path'] in ('HKEY_CURRENT_USER','HKEY_LOCAL_MACHINE')):
            row['supported'] = False  # Observed physical user hives have no runtime ownership mapping.
        row['virtual_supported'] = row['supported'] and not row['path'].lower().endswith('.lnk')
        if row['kind'] in ('registry', 'com', 'services'):
            row['summary'] = str(len((row['after'] or {}).get('values', []))) + ' знач.; вид ' + str(row['view'])
        else:
            row['summary'] = str(len(row['members'])) + ' файл.; ' + str(sum(x['bytes'] for x in row['members'])) + ' байт'
    return rows


def suggestions(snapshot):
    """Propose from observed registration evidence, never guess an executable by name."""
    _, values = registry_index(snapshot['registry']); names = []; exe = []
    for value in values.values():
        if value['type'] not in (1, 2):
            continue
        try:
            text = bytes.fromhex(value['data_hex']).decode('utf-16-le').rstrip('\0')
        except UnicodeError:
            continue
        key = value['key'].casefold(); name = value['name'].casefold()
        if '\\uninstall\\' in key and name == 'displayname' and text.strip():
            names.append(dict(name=text, evidence=value['key'] + ' → DisplayName'))
        if '\\app paths\\' in key and name == '' or '\\uninstall\\' in key and name == 'displayicon':
            path = text.strip('"').split(',')[0].strip('"')
            if path.lower().endswith('.exe') and str(Path(path)).casefold() in snapshot['files']:
                exe.append(dict(path=path, evidence=value['key'] + ' → ' + (value['name'] or '(По умолчанию)')))
    return dict(names=names, executables=exe)


class Preparation:
    def __init__(self, project):
        self.project = Path(project).resolve()
        no_reparse(self.project)
        self.identity = read_identity(self.project / 'project.json', portable=False)
        self.folder = self.project / 'preparation'
        no_reparse(self.folder)
        self.path = self.folder / 'workflow.json'

    @contextmanager
    def lock(self):
        import msvcrt
        with (self.folder / 'operation.lock').open('a+b') as stream:
            stream.seek(0); stream.write(b'0'); stream.flush(); stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ValueError('Проект занят другой операцией') from None
            try:
                yield
            finally:
                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)

    def read(self):
        if not self.path.exists():
            return dict(format='ntbox-preparation-workflow', version=2, project_id=self.identity['project_id'],
                        revision=0, name='' if self.identity['name'] == 'Новый проект' else self.identity['name'],
                        installer='', installer_identity=None, scope=defaults(), expanded_scan=False, step=0, maximum_step=0,
                        installation_complete=False, snapshots={}, resources=[], traces=[], suggestions={}, output=None)
        state = json.loads(self.path.read_text(encoding='utf-8'))
        if state.get('format') != 'ntbox-preparation-workflow' or state.get('version') != 2 or state.get('project_id') != self.identity['project_id']:
            raise ValueError('Нужен проект текущего формата подготовки 2. Создайте новый проект для быстрого сканирования; прежние материалы не изменены.')
        return state

    def snapshot(self, state, name):
        file = self.folder / state['snapshots'][name]['file']
        if digest(file) != state['snapshots'][name]['sha256']:
            raise ValueError('Saved snapshot hash differs')
        result = json.loads(file.read_text(encoding='utf-8'))
        if result.get('format') != 'ntbox-preparation-snapshot' or result.get('version') != 2:
            raise ValueError('Нужен снимок текущего формата 2')
        return result

    def commit(self, state):
        state['revision'] += 1
        save(self.path, state)
        return self.status(state)

    def status(self, state=None):
        state = state or self.read()
        annotate(state['resources'])
        if not state['traces'] and 'runtime' not in state['snapshots']:
            for row in state['resources']:
                row['trace_text'] = 'Не выполнялся'
        return dict(state, scope_presets=dict(standard=defaults(), expanded=defaults(True)))

    def run(self, operation, request=None, *, sampler=take_snapshot):
        request = request or {}
        if operation == 'status':
            return self.status()
        require_external(self.project)
        self.folder.mkdir(exist_ok=True)
        with self.lock():
            state = self.read()
            if request.get('revision') != state['revision']:
                raise ValueError('Проект изменён. Перечитайте его перед действием.')
            if state['output'] and operation != 'navigate':
                raise ValueError('Комплект создан. Этот цикл подготовки завершён.')
            if operation == 'navigate':
                step = request.get('step')
                if type(step) is not int or not 0 <= step <= state['maximum_step']:
                    raise ValueError('Этот шаг ещё недоступен')
                state['step'] = step
            elif operation == 'configure':
                if state['maximum_step'] != 0:
                    raise ValueError('Параметры снимка уже зафиксированы')
                state['name'] = request.get('name', '').strip()
                if type(request.get('expanded_scan', False)) is not bool:
                    raise ValueError('Boolean expanded_scan required')
                state['expanded_scan'] = request.get('expanded_scan', False)
                if 'scope' not in request:
                    state['scope'] = defaults(state['expanded_scan'])
                state['installer'] = request.get('installer', '').strip()
                state['installer_identity'] = None
                if state['installer']:
                    path = Path(state['installer']); no_reparse(path)
                    if not path.is_file() or path.suffix.lower() not in ('.exe', '.msi'):
                        raise ValueError('Выберите существующий EXE/MSI установщик')
                    state['installer_identity'] = dict(path=str(path), sha256=digest(path), bytes=path.stat().st_size)
                if 'scope' in request:
                    scope = request['scope']
                    if not isinstance(scope.get('file_roots'), list) or not isinstance(scope.get('registry_scopes'), list):
                        raise ValueError('Explicit file roots and registry scopes required')
                    for value in scope['file_roots']:
                        path = Path(value)
                        if not path.is_absolute() or not path.is_dir():
                            raise ValueError('Existing absolute file snapshot root required')
                        no_reparse(path)
                    state['scope'] = scope
            elif operation in ('before', 'after', 'runtime'):
                if operation == 'before' and state['maximum_step'] != 0 or operation == 'after' and not state['installation_complete'] or operation == 'runtime' and 'after' not in state['snapshots']:
                    raise ValueError('Предыдущий шаг не завершён')
                if operation in state['snapshots'] and operation != 'runtime':
                    raise ValueError('Снимок уже зафиксирован; создайте новый проект для другого цикла')
                exclusions = [self.project.parent, self.project.parent.parent / 'Portables']
                exclusions.extend(Path(x).absolute() for x in request.get('exclusions', []))
                if state['snapshots']:
                    baseline = self.snapshot(state, 'before')
                    exclusions = [Path(p) for p in baseline['exclusions']]
                progress_file = self.folder / 'progress.json'
                def report(value):
                    save(progress_file, dict(value,operation=operation))
                snap = sampler(state['scope'], exclusions, progress=report) if sampler is take_snapshot else sampler(state['scope'], exclusions)
                file = operation + '-' + uuid.uuid4().hex + '.json'
                saving = time.perf_counter()
                report(dict(phase='saving',files=sum(not f['directory'] for f in snap['files'].values()),seconds=snap['timings']['scan_seconds']))
                save(self.folder / file, snap)
                state['snapshots'][operation] = dict(file=file, sha256=digest(self.folder / file),
                                                   complete=snap['complete'], issues=len(snap['issues']) + len(snap['registry']['issues']),
                                                   timings=dict(snap['timings'], save_seconds=time.perf_counter()-saving),
                                                   files=sum(not f['directory'] for f in snap['files'].values()))
                report(dict(phase='done',seconds=snap['timings']['scan_seconds']+time.perf_counter()-saving))
                if operation == 'before':
                    state['maximum_step'] = state['step'] = 1
                elif operation == 'after':
                    baseline = self.snapshot(state, 'before')
                    state['resources'] = changed_resources(baseline, snap)
                    # Only changed installation registrations are naming evidence.
                    filtered = dict(snap, registry=dict(snap['registry'], roots=[]))
                    keys = {(r['view'], r['path'].casefold()) for r in state['resources'] if r['kind'] == 'registry'}
                    for root in snap['registry']['roots']:
                        filtered['registry']['roots'].append(dict(root, keys=[k for k in root['keys'] if (root['scope']['view'], k['path'].casefold()) in keys]))
                    state['suggestions'] = suggestions(filtered)
                    names = list(dict.fromkeys(x['name'] for x in state['suggestions']['names']))
                    if not state['name'] and len(names) == 1:
                        state['name'] = names[0]
                    state['maximum_step'] = 4; state['step'] = 2
                else:
                    baseline = self.snapshot(state, 'after'); existing = {r['id']: r for r in state['resources']}
                    for row in changed_resources(baseline, snap):
                        action = row['snapshot_action']
                        if row['id'] not in existing:
                            row['snapshot_action'] = None; state['resources'].append(row); existing[row['id']] = row
                        current = existing[row['id']]
                        current.update(runtime_action=action, runtime_after=row['after'], runtime_members=row['members'], runtime_directories=row.get('directories', []))
                    # A selected new directory remains one choice when its files change at runtime.
                    # Preserve installation evidence; use the latest verified members for export.
                    latest_keys, _ = registry_index(snap['registry'])
                    for current in state['resources']:
                        if current['kind'] == 'files':
                            path = Path(current['path']); latest = snap['files'].get(str(path).casefold())
                            if (current['after'] or {}).get('directory'):
                                members = [v for v in snap['files'].values() if not v['directory'] and inside(Path(v['path']), path)]
                                directories = [v for v in snap['files'].values() if v['directory'] and inside(Path(v['path']), path)]
                                original = {m['path'].casefold(): file_signature(m) for m in current['members']}
                                if original != {m['path'].casefold(): file_signature(m) for m in members}:
                                    current['runtime_action'] = 'modified' if latest else 'removed'
                                current.update(runtime_after=latest, runtime_members=members, runtime_directories=directories)
                            elif current['snapshot_action'] is not None:
                                current['runtime_after'] = latest
                                current['runtime_members'] = [latest] if latest else []
                        elif current['kind'] in ('registry', 'com') and (current['view'], current['path'].casefold()) not in latest_keys:
                            current['runtime_after'] = None
                    # Repeated work sessions use after-install as their fixed baseline.
            elif operation == 'install':
                if 'before' not in state['snapshots'] or not state['installer_identity']:
                    raise ValueError('Нужны снимок до и выбранный установщик')
                installer = Path(state['installer']); no_reparse(installer)
                if digest(installer) != state['installer_identity']['sha256']:
                    raise ValueError('Установщик изменился после выбора')
                os.startfile(installer)
                state['installer_started_utc'] = now()
                # Completion is deliberately a separate, explicit human action.
            elif operation == 'installed':
                if 'before' not in state['snapshots']:
                    raise ValueError('Сначала нужен снимок до установки')
                state['installation_complete'] = True; state['maximum_step'] = max(2, state['maximum_step']); state['step'] = 2
            elif operation == 'selection':
                if 'after' not in state['snapshots']:
                    raise ValueError('Сначала нужен второй снимок')
                choices = request.get('choices', [])
                by_id = {r['id']: r for r in annotate(state['resources'])}
                if len({x['id'] for x in choices}) != len(choices):
                    raise ValueError('Duplicate selection identity')
                for choice in choices:
                    row = by_id[choice['id']]
                    for field in ('collect', 'virtualize'):
                        if type(choice.get(field)) is not bool:
                            raise ValueError('Boolean selection flags required')
                        if choice[field] and not row['supported' if field == 'collect' else 'virtual_supported']:
                            raise ValueError('Этот ресурс не поддерживает выбранное действие')
                        row[field] = choice[field]
                state['name'] = request.get('name', state['name']).strip()
            elif operation == 'trace-import':
                if 'after' not in state['snapshots']:
                    raise ValueError('Нужен снимок после установки')
                from ntbox.external_trace import analyze
                path = Path(request['path']); no_reparse(path)
                report = analyze(path, request['pids'])
                file = 'trace-' + report['source']['sha256'] + '.csv'
                target = self.folder / file
                if not target.exists():
                    shutil.copyfile(path, target)
                if digest(target) != report['source']['sha256']:
                    raise ValueError('Trace bytes changed during copy')
                report_file = file + '.json'; save(self.folder / report_file, report)
                if not any(t['file'] == file for t in state['traces']):
                    state['traces'].append(dict(file=file, report=report_file, events=report['selected_events'], complete=False))
                # CSV has no dependable WOW64 view, so never attach registry events to an arbitrary view.
                for resource in report['resources']:
                    if resource['kind'] != 'file' or not resource['results'].get('SUCCESS'):
                        continue
                    paths = [Path(e['path']) for e in resource['examples'] if e['result'] == 'SUCCESS']
                    for row in state['resources']:
                        if row['kind'] != 'files' or not any(inside(p, Path(row['path'])) for p in paths):
                            continue
                        op = {'ReadFile': 'Чтение', 'WriteFile': 'Запись'}.get(resource['operation'])
                        if op and op not in row['trace']:
                            row['trace'].append(op)
            elif operation == 'build':
                result = self.build(state, request)
                state['output'] = result; state['step'] = 4
            else:
                raise ValueError('Unknown preparation operation')
            # Name metadata is separate from observed resource paths.
            if state['name']:
                from ntbox.project_identity import validate
                record = dict(self.identity, name=state['name']); validate(record, portable=False)
                save(self.project / 'project.json', record)
            return self.commit(state)

    def build(self, state, request):
        """Materialize only explicitly selected evidence, then use the existing packager."""
        from ntbox.profile_preparation import dumps_config
        from tools.package_manual import create
        if 'after' not in state['snapshots'] or not state['name']:
            raise ValueError('Нужны второй снимок и название проекта')
        destination = require_external(request['destination']); no_reparse(destination)
        if destination.exists() or inside(destination, self.project) or inside(self.project, destination):
            raise ValueError('Нужна новая отдельная папка комплекта')
        executable = Path(request['executable']).absolute(); no_reparse(executable)
        rows = [r for r in state['resources'] if r['collect'] or r['virtualize']]
        # Unrelated denied Windows branches do not invalidate a captured application folder.
        # An unreadable selected subtree must never silently turn into an empty portable one.
        for label in state['snapshots']:
            snap = self.snapshot(state, label)
            for row in rows:
                if not annotate([row])[0]['supported']:
                    raise ValueError('Выбранный ресурс отсутствует после работы: ' + row['path'])
                issues = snap['issues'] if row['kind'] == 'files' else snap['registry']['issues']
                for issue in issues:
                    if row['kind'] != 'files' and issue.get('view') != row['view']:
                        continue
                    a, b = row['path'].rstrip('\\').casefold(), issue['path'].rstrip('\\').casefold()
                    if a == b or a.startswith(b + '\\') or b.startswith(a + '\\'):
                        raise ValueError('Выбранная область прочитана не полностью: ' + issue['path'])
        chosen_files = [f for r in rows if r['kind'] == 'files' and r['collect'] for f in r.get('runtime_members', r['members'])]
        entry = next((f for f in chosen_files if f['path'].casefold() == str(executable).casefold()), None)
        if entry is None or executable.suffix.lower() != '.exe':
            raise ValueError('EXE запуска должен входить в выбранные файлы')
        app_root = executable.parent
        # The selected directory containing the entry establishes the application root.
        ancestors = [Path(r['path']) for r in rows if r['kind'] == 'files' and r['collect'] and (r['after'] or {}).get('directory') and inside(executable, Path(r['path']))]
        if ancestors:
            app_root = min(ancestors, key=lambda p: len(p.parts))
        arch = request.get('architecture', 'x64')
        if arch not in ('x86', 'x64'):
            raise ValueError('Explicit x86/x64 architecture required')
        try:
            with executable.open('rb') as stream:
                if stream.read(2) != b'MZ':
                    raise ValueError('EXE запуска не является PE')
                stream.seek(60); offset = struct.unpack('<I', stream.read(4))[0]
                stream.seek(offset)
                if stream.read(4) != b'PE\0\0':
                    raise ValueError('EXE запуска не является PE')
                machine = struct.unpack('<H', stream.read(2))[0]
        except struct.error:
            raise ValueError('Повреждён PE-заголовок EXE запуска') from None
        if machine != (0x8664 if arch == 'x64' else 0x14c):
            raise ValueError('Выбранная архитектура не совпадает с EXE запуска')
        view = 32 if arch == 'x86' else 64
        if any(r['collect'] and r['kind'] in ('registry', 'com') and r['view'] != view for r in rows):
            raise ValueError('Этот упаковщик принимает один вид реестра за сборку. Выберите вид архитектуры запуска.')
        stage = self.folder / ('source-' + uuid.uuid4().hex); stage.mkdir()
        (stage / 'App').mkdir(); (stage / 'registry').mkdir()
        mappings = []; copied = set(); registry_keys = []; owned = []; redirects = []
        collection_file = self.folder / ('collection-' + uuid.uuid4().hex + '.jsonl')
        for row in rows:
            if row['kind'] in ('registry', 'com'):
                if row['virtualize']:
                    owned.append(row['path'])
                if row['collect']:
                    registry_keys.append(row.get('runtime_after', row['after']))
                continue
            if row['kind'] != 'files':
                raise ValueError('Tasks and services cannot be activated by this wizard')
            source = Path(row['path'])
            target = 'App' + ('/' + source.relative_to(app_root).as_posix() if source != app_root else '') if inside(source, app_root) else 'App/_resources/' + row['id']
            mappings.append(dict(source=str(source), target=target))
            if row['virtualize']:
                redirect = str(source)
                for variable in ('LOCALAPPDATA', 'APPDATA', 'ProgramData', 'ProgramFiles(x86)', 'ProgramFiles'):
                    base = os.environ.get(variable)
                    if base and inside(source, Path(base)):
                        suffix = source.relative_to(Path(base))
                        if suffix.parts:
                            redirect = '%' + variable + '%\\' + str(suffix)
                        break
                redirects.append(dict(source=redirect, target=target))
            if row['collect']:
                members = row.get('runtime_members', row['members'])
                directory = (row.get('runtime_after', row['after']) or {}).get('directory')
                if directory:
                    directories = row.get('runtime_directories', row['directories'])
                    verify_directory_members(source, members, directories)
                    for item in directories:
                        relative_dir = Path(item['path']).relative_to(source).as_posix()
                        (stage / target / relative_dir).mkdir(parents=True, exist_ok=True)
                for member in row.get('runtime_members', row['members']):
                    path = Path(member['path']); no_reparse(path)
                    relative = target + ('/' + path.relative_to(source).as_posix() if path != source else '')
                    if relative.casefold() in copied:
                        continue
                    evidence = collect_file(path, stage / relative, member)
                    evidence['target'] = relative
                    with collection_file.open('a', encoding='utf-8') as audit:
                        audit.write(json.dumps(evidence, ensure_ascii=True) + '\n')
                    copied.add(relative.casefold())
                if directory:
                    verify_directory_members(source, members, directories)
        config = dict(version=1,
                      application=dict(id=state['name'], executable='App/' + executable.relative_to(app_root).as_posix(), working_directory='App/' + executable.parent.relative_to(app_root).as_posix(), arguments=[], mode='portable', children='inherit'),
                      storage=dict(payload='App', state='.ntbox/state', logs='.ntbox/logs'),
                      registry=dict(snapshot='registry/base.reg', path_rules='registry/paths.json', owned_keys=sorted(set(owned))),
                      redirects=redirects)
        if any(r['kind'] == 'com' and r['virtualize'] for r in rows):
            config['com'] = dict(registry_discovery=True)
        (stage / 'registry/base.reg').write_bytes(write_reg(dict(keys=registry_keys)))
        save(stage / 'registry/paths.json', dict(version=1, prefixes=mappings, system_components={}, state_values=[], clear_history_keys=[]))
        (stage / 'ntbox.toml').write_text(dumps_config(config), encoding='utf-8')
        # package_manual refuses existing outputs, preserves identity and compiles all plans.
        # Its intermediate work remains in Lab. Rename only a fully validated fresh kit.
        ready = self.folder / ('ready-' + uuid.uuid4().hex)
        create(stage / 'ntbox.toml', ready, arch=arch, project_file=self.project / 'project.json')
        destination.parent.mkdir(parents=True, exist_ok=True)
        if ready.stat().st_dev != destination.parent.stat().st_dev:
            # Copy to a new sibling on the destination volume; publish only after verifying bytes.
            sibling = destination.parent / ('.ntbox-ready-' + uuid.uuid4().hex)
            shutil.copytree(ready, sibling)
            for path in ready.rglob('*'):
                if path.is_file() and digest(path) != digest(sibling / path.relative_to(ready)):
                    raise ValueError('Output copy hash differs')
            ready = sibling
        if destination.exists():
            raise ValueError('Папка результата появилась во время сборки')
        ready.rename(destination)
        return dict(path=str(destination), architecture=arch, files=len(copied), created_utc=now(),
                    collection=str(collection_file), file_comparison='metadata-only',
                    snapshot_coverage_complete=all(x['complete'] for x in state['snapshots'].values()),
                    portability_validated=False, host_cleanup_performed=False)
