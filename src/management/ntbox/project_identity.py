"""Current project identity contract. No readers or upgrades for prior formats."""
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid
import unicodedata


def checked_id(value):
    if not isinstance(value, str):
        raise ValueError('Project/build ID must be a UUID string')
    try:
        result = uuid.UUID(value)
    except ValueError as exc:
        raise ValueError('Invalid project/build UUID') from exc
    if not result.int or str(result) != value.lower():
        raise ValueError('Expected nonempty UUID in canonical D format')
    return str(result)


def validate(record, *, portable):
    expected = 'ntbox-portable-project' if portable else 'ntbox-project'
    if not isinstance(record, dict) or record.get('format') != expected or type(record.get('version')) is not int or record['version'] != 1:
        raise ValueError('Unsupported current project identity format')
    checked_id(record.get('project_id'))
    name = record.get('name')
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120 or any(unicodedata.category(c) == 'Cc' for c in name):
        raise ValueError('Invalid project name')
    if portable:
        checked_id(record.get('build_id'))
    return record


def read(path, *, portable):
    path = Path(path)
    current = path.absolute()
    while True:
        if current.is_symlink() or (current.exists() and getattr(current.stat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('Linked identity path: ' + str(current))
        if current.parent == current:
            break
        current = current.parent
    if path.stat().st_size > 128 * 1024:
        raise ValueError('Identity file too large')
    return validate(json.loads(path.read_text(encoding='utf-8-sig')), portable=portable)


def new_record(name, *, project_id=None, portable=False):
    record = dict(format='ntbox-portable-project' if portable else 'ntbox-project', version=1,
                  project_id=checked_id(project_id) if project_id is not None else str(uuid.uuid4()),
                  name=name, created_utc=datetime.now(timezone.utc).isoformat())
    if portable:
        record['build_id'] = str(uuid.uuid4())
    return validate(record, portable=portable)


def for_output(source_root, name, project_file=None):
    """Explicit Lab origin or current source identity; raw inputs start a new project."""
    source_file = Path(source_root) / '.ntbox/project.json'
    source = read(source_file, portable=True) if source_file.exists() else None
    project = read(project_file, portable=False) if project_file is not None else None
    if source and project and checked_id(source['project_id']) != checked_id(project['project_id']):
        raise ValueError('Source and Lab project IDs differ')
    origin = project or source
    return new_record(origin['name'] if origin else name,
                      project_id=origin['project_id'] if origin else None, portable=True)


def write_new(path, record, *, portable):
    validate(record, portable=portable)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=True, indent=2) + '\n')
