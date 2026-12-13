"""Authoritative Lab profile, reproducible preview and guarded in-place publication.

Payload is read in place. Only TOML/REG/path policy are imported; no application
copy, checkpoint or browser profile is stored among source inputs.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import uuid

from ntbox.bundle import load, local as _local
from ntbox.project_identity import read as identity, new_record
from ntbox.registry import decode_reg
from ntbox.state_rebase import rebase

PLANS = ('launch','processes','base','owned','directories','redirects','trace','registry-trace','credentials','state-access','com','bootstrap')

def local(root,name):
    result=_local(root,name)
    no_links(Path(root)/name.replace(chr(92),'/'))
    return result

def machine(path):
    with no_links(path).open('rb') as f:
        dos=f.read(64)
        if len(dos)!=64 or dos[:2]!=b'MZ':raise ValueError('Not a PE executable')
        f.seek(struct.unpack_from('<I',dos,60)[0]);header=f.read(6)
    if len(header)!=6 or header[:4]!=b'PE\0\0':raise ValueError('Invalid PE header')
    return struct.unpack_from('<H',header,4)[0]


def no_links(path):
    p = Path(path).absolute()
    while True:
        if p.is_symlink() or (p.exists() and getattr(p.stat(),'st_file_attributes',0)&0x400):
            raise ValueError('Linked path is not supported: '+str(p))
        if p.parent == p:break
        p = p.parent
    return Path(path)


def sha(path):
    no_links(path)
    if not Path(path).exists():return None
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def json_bytes(value):return (json.dumps(value,ensure_ascii=True,indent=2)+'\n').encode('utf-8')


def atomic(path, raw):
    path = no_links(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_name('.ntbox-profile-'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()


@contextmanager
def guard(path, *, create=True):
    """Exclusive Windows handle also honors the native broker's share=0 lock."""
    path = no_links(path)
    if not path.exists() and not create:
        yield;return
    if create:path.parent.mkdir(parents=True,exist_ok=True)
    if os.name != 'nt':raise OSError('Profile transactions require Windows locking')
    import ctypes
    from ctypes import wintypes as w
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE];k.CreateFileW.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    existed=path.exists()
    handle=k.CreateFileW(str(path),0xC0000000,0,None,3 if existed else 1,0x80|(0x04000000 if not existed else 0),None)
    if handle == w.HANDLE(-1).value:raise OSError('Проект занят или приложение работает. Закройте его и повторите операцию.')
    try:yield
    finally:k.CloseHandle(handle)


def context(project, bundle):
    project=no_links(Path(project).absolute()).resolve();bundle=no_links(Path(bundle).absolute()).resolve()
    if project==bundle or project.is_relative_to(bundle) or bundle.is_relative_to(project):raise ValueError('Project and portable must be separate')
    p=identity(project/'project.json',portable=False);b=identity(bundle/'.ntbox/project.json',portable=True)
    for name in ('profile','runs','backups'):no_links(project/name)
    if p['project_id'].lower()!=b['project_id'].lower():raise ValueError('Project IDs differ')
    data=load(bundle/'ntbox.toml',check_files=False)
    if data['config']['application']['mode']!='portable':raise ValueError('Working profile requires portable mode')
    return project,bundle,p,b,data


def inputs(root):
    data=load(root/'ntbox.toml',check_files=False)
    return ['ntbox.toml',*(data['paths'][k].relative_to(root).as_posix() for k in ('snapshot','path_rules'))]


def generated(root):
    paths=['ntbox.toml','.ntbox/project.json',*(f'.ntbox/{n}.bin' for n in PLANS)]
    data=load(root/'ntbox.toml',check_files=False)
    paths+= [data['paths'][k].relative_to(root).as_posix() for k in ('snapshot','path_rules')]
    paths+=['Start.exe','.ntbox/runtime/ntbox_runtime.dll','.ntbox/runtime/ntbox_broker.exe','.ntbox/runtime/ntbox_managed.dll','.ntbox/runtime/licenses/MinHook.txt']
    for p in root.rglob('ntbox-com-*.manifest*'):
        if p.is_file():paths.append(p.relative_to(root).as_posix())
    return sorted(set(paths))


def controls(root, names):return {name:sha(local(root,name)) for name in sorted(set(names))}


def assets(root, data):
    payload=local(root,data['storage']['payload']);state=local(root,data['storage']['state']);logs=local(root,data['storage']['logs'])
    result={}
    # File names/existence affect path and COM resolution; hashes detect changed binaries.
    for directory, dirs, files in os.walk(payload):
        folder=Path(directory)
        dirs[:]=[d for d in dirs if folder/d not in (state,logs,root/'.ntbox')]
        for d in dirs:no_links(folder/d)
        for name in files:
            path=folder/name;rel=path.relative_to(root).as_posix()
            if name.startswith('ntbox-com-') and '.manifest' in name:continue
            if path in (root/'ntbox.toml',root/'Start.exe',root/'build-info.json',root/'READ ME.txt'):continue
            result[rel]=sha(path)
    return result


def manifest(profile):
    raw=json.loads((profile/'working.json').read_text(encoding='utf-8'))
    if raw.get('format')!='ntbox-working-profile' or raw.get('version')!=1:raise ValueError('Unsupported working profile')
    return raw


def pending(project):
    return [r.name[8:] for r in (project/'runs').glob('profile-*') if (project/'backups'/r.name/'transaction.json').exists() and not (r/'applied.json').exists() and not (r/'rollback.json').exists()]


def revision(profile):
    paths=manifest(profile)['inputs']+['working.json']
    return hashlib.sha256(json_bytes(controls(profile,paths))).hexdigest()


def text_file(path):
    raw=path.read_bytes()
    if len(raw)>16*1024*1024:raise ValueError('File exceeds editor limit (16 MB)')
    if path.suffix.lower()=='.reg' or raw.startswith((b'\xff\xfe',b'\xfe\xff')):return decode_reg(raw)
    return raw.decode('utf-8-sig')


def status(project,bundle):
    project,bundle,p,b,data=context(project,bundle);profile=project/'profile'
    published=dict(storage=data['config']['storage'],files=inputs(bundle),build_id=b['build_id'])
    if not (profile/'working.json').is_file():return dict(imported=False,project_id=p['project_id'],published=published)
    m=manifest(profile)
    if m['project_id']!=p['project_id']:raise ValueError('Working profile ID differs')
    files=m['inputs'];validation_error=None
    try:load(profile/'ntbox.toml',check_files=False)
    except Exception as error:validation_error=str(error)
    result=dict(imported=True,revision=revision(profile),files=files,recovery=pending(project),
                text=text_file(profile/'ntbox.toml'),file='ntbox.toml',
                drift=controls(bundle,m['baseline'])!=m['baseline'],source_build_id=m['build_id'],validation_error=validation_error,published=published)
    if validation_error is None:
        from ntbox.profile_settings import view
        config=load(profile/'ntbox.toml',check_files=False)['config']
        result.update(settings=view(config),storage=config['storage'],bootstrap=config['application'].get('bootstrap','launcher'),
                      resources=[dict(path=n,bytes=local(profile,n).stat().st_size if local(profile,n).exists() else 0) for n in files],
                      payload_files=len(m['assets']),com_classes=len(config.get('com',{}).get('classes',[])),
                      com_discovery=config.get('com',{}).get('registry_discovery',False))
    return result


def save_settings(project,bundle,changes,expected_revision):
    from ntbox.profile_settings import patch
    info=status(project,bundle)
    if not info['imported'] or info['revision']!=expected_revision:raise ValueError('Рабочий профиль изменился. Обновите его перед сохранением.')
    if info['validation_error']:raise ValueError('Сначала исправьте TOML в исходниках: '+info['validation_error'])
    updated=patch(info['text'],changes)
    return save_file(project,bundle,'ntbox.toml',updated,expected_revision)


def import_profile(project,bundle, *, expected_revision=None):
    project,bundle,p,b,data=context(project,bundle);profile=project/'profile'
    with guard(project/'.profile.lock'):
        if pending(project):raise ValueError('Complete transaction recovery before importing')
        old=(profile/'working.json').exists()
        if old and revision(profile)!=expected_revision:raise ValueError('Рабочий профиль уже есть или изменился. Для повторного импорта нужна его текущая ревизия.')
        if not old and profile.exists() and any(profile.iterdir()):raise ValueError('Profile folder is not empty; existing files were preserved')
        stage=Path(tempfile.mkdtemp(prefix='.profile-import-',dir=project))
        try:
            names=inputs(bundle)
            if len({n.casefold() for n in names})!=3 or 'working.json' in {n.casefold() for n in names}:raise ValueError('Profile inputs overlap')
            for name in names:
                target=local(stage,name);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(no_links(local(bundle,name)),target)
            m=dict(format='ntbox-working-profile',version=1,project_id=p['project_id'],build_id=b['build_id'],inputs=names,
                   baseline=controls(bundle,generated(bundle)),assets=assets(bundle,data['config']),imported_utc=datetime.now(timezone.utc).isoformat())
            (stage/'working.json').write_bytes(json_bytes(m))
            if controls(bundle,m['baseline'])!=m['baseline']:raise ValueError('Portable changed during import')
            backup=None
            if old:
                backup=project/'backups'/('import-'+uuid.uuid4().hex);backup.parent.mkdir(exist_ok=True)
                assert profile.resolve().is_relative_to(project) and backup.resolve().is_relative_to(project)
                os.replace(profile,backup)
            elif profile.exists():profile.rmdir()
            try:os.replace(stage,profile)
            except Exception:
                if backup is not None and backup.exists() and not profile.exists():os.replace(backup,profile)
                raise
        finally:
            if stage.exists():
                assert stage.resolve().is_relative_to(project) and stage.name.startswith('.profile-import-')
                shutil.rmtree(stage)
    return status(project,bundle)


def read_file(project,bundle,name):
    result=status(project,bundle);profile=Path(project)/'profile'
    if not result['imported'] or name not in result['files']:raise ValueError('Unknown working-profile input')
    path=local(profile,name);result.update(file=name,text=text_file(path) if path.exists() else '');return result


def save_file(project,bundle,name,text,expected_revision):
    project,bundle,p,b,data=context(project,bundle);profile=project/'profile'
    with guard(project/'.profile.lock'):
        if pending(project):raise ValueError('Complete transaction recovery before editing')
        if revision(profile)!=expected_revision:raise ValueError('Профиль изменился извне. Обновите его перед сохранением.')
        names=manifest(profile)['inputs']
        if name not in names:raise ValueError('Unknown working-profile input')
        target=local(profile,name);no_links(target)
        if name=='ntbox.toml':
            with tempfile.TemporaryDirectory(prefix='.profile-validate-',dir=project) as directory:
                f=Path(directory)/'ntbox.toml';f.write_text(text,encoding='utf-8');candidate=load(f,check_files=False)
                for key,original in zip(('snapshot','path_rules'),names[1:]):
                    relative=candidate['paths'][key].relative_to(Path(directory)).as_posix()
                    if relative!=original:raise ValueError('Перемещение исходных REG/path policy требует отдельной операции. Редактируйте их текущие файлы.')
        elif name==names[1]:
            from ntbox.native_profile import parse_snapshot
            parse_snapshot(text.encode('utf-8'))
        else:
            policy=json.loads(text)
            if not isinstance(policy,dict) or type(policy.get('version')) is not int or policy['version']!=1:raise ValueError('Unsupported path policy')
        encoding='utf-16' if target.exists() and target.read_bytes().startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8'
        raw=text.encode(encoding)
        if len(raw)>16*1024*1024:raise ValueError('File exceeds editor limit (16 MB); no changes saved')
        atomic(target,raw)
    return read_file(project,bundle,name)


def require_profile_only(project,bundle,profile):
    selection=local(profile,'composition.json')
    if selection.exists():
        from ntbox.composition import Resources
        composition=Resources(project,bundle)
        if composition.missing_choices or any(not value for value in composition.choices.values()):
            raise ValueError('Есть исключения состава. Используйте «Собрать новый комплект» в ресурсах; обычное применение меняет только профиль.')


def preview(project,bundle):
    project,bundle,p,b,old=context(project,bundle);profile=project/'profile'
    with guard(project/'.profile.lock'),guard(Path(str(old['paths']['state']/'registry-test.bin')+'.lock'),create=False):
        require_profile_only(project,bundle,profile)
        if status(project,bundle).get('recovery'):raise ValueError('Незавершённое применение: сначала выполните восстановление из резервной копии.')
        m=manifest(profile);rev=revision(profile)
        if controls(bundle,m['baseline'])!=m['baseline'] or assets(bundle,old['config'])!=m['assets']:
            raise ValueError('Портативка изменилась после импорта. Повторно импортируйте её с сохранением прежнего рабочего профиля в backup.')
        proposed=load(profile/'ntbox.toml',check_files=False)['config']
        if proposed['application']['mode']!='portable':raise ValueError('Only portable profiles can be published')
        for name in ('payload','state'):
            if proposed['storage'][name]!=old['config']['storage'][name]:raise ValueError('Перемещение payload/state требует отдельного переноса данных; сохранённые данные не перемещены.')
        state=old['paths']['state']/'registry-test.bin'
        from ntbox.file_plan import redirect_source
        updated={redirect_source(r['source']).casefold():local(bundle,r['target']) for r in proposed.get('redirects',[])}
        for rule in old['config'].get('redirects',[]):
            target=local(bundle,rule['target'])
            if updated.get(redirect_source(rule['source']).casefold())!=target and target.is_relative_to(old['paths']['state']) and target.exists() and (target.is_file() or any(x.is_file() for x in target.rglob('*'))):
                raise ValueError('Изменение действующего перенаправления требует явного переноса его пользовательских данных.')
        run_id=uuid.uuid4().hex;run=project/'runs'/('profile-'+run_id);stage=run/'artifacts';stage.mkdir(parents=True)
        frozen=run/'inputs'
        for name in inputs(profile):
            target=local(frozen,name);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(local(profile,name),target)
        if controls(frozen,inputs(profile))!=controls(profile,inputs(profile)):raise ValueError('Working inputs changed while freezing')
        from tools.package_lifecycle import package
        exe=local(bundle,proposed['application']['executable']);image_machine=machine(exe)
        arch='x86' if image_machine==0x14c else 'x64' if image_machine==0x8664 else None
        if arch is None:raise ValueError('Unsupported executable architecture')
        if sha(bundle/'.ntbox/base.bin') is None:raise ValueError('Portable base is missing')
        old_machine=machine(old['paths']['executable'])
        if image_machine!=old_machine:raise ValueError('Changing architecture requires a new portable build')
        references=[proposed['application']['executable']]
        references.extend(proposed['application'][k] for k in ('bootstrap_dll','bootstrap_module') if k in proposed['application'])
        for entry in proposed.get('com',{}).get('classes',[]):references.extend([entry['server'],*entry.get('managed',{}).get('dependencies',[])])
        read_set=controls(bundle,references)
        if any(v is None for v in read_set.values()):raise ValueError('A required application/adapter/COM file is missing')
        new_identity=new_record(p['name'],project_id=p['project_id'],portable=True)
        package(frozen/'ntbox.toml',arch,resource_root=bundle,output_root=stage,project_identity=new_identity)
        if struct.unpack_from('<I',(stage/'.ntbox/owned.bin').read_bytes(),4)[0]==0:raise ValueError('Текущему runtime нужна хотя бы одна выбранная ветка реестра. Пустой owned plan не будет опубликован.')
        for name in inputs(profile):
            dest=local(stage,name);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(no_links(local(frozen,name)),dest)
        staged={x.relative_to(stage).as_posix() for x in stage.rglob('*') if x.is_file() and not x.is_relative_to(stage/'.ntbox/reports')}
        state_hash=sha(state);state_note=None
        if state_hash:
            raw,state_note=rebase((bundle/'.ntbox/base.bin').read_bytes(),state.read_bytes(),(stage/'.ntbox/base.bin').read_bytes())
            state_name=state.relative_to(bundle).as_posix();dest=local(stage,state_name);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw);staged.add(state_name)
        old_managed=set(m['baseline']);actions=[]
        for name in sorted(old_managed|staged):
            target=local(bundle,name);before=sha(target);after=sha(local(stage,name)) if name in staged else None
            if name not in old_managed and before is not None and target!=state:raise ValueError('New profile would overwrite an unowned file: '+name)
            if target.is_relative_to(old['paths']['state']) and target!=state:raise ValueError('Profile would overwrite user data')
            if before!=after:actions.append(dict(path=name,before=before,after=after))
        if revision(profile)!=rev or controls(frozen,inputs(profile))!=controls(profile,inputs(profile)) or controls(bundle,m['baseline'])!=m['baseline'] or sha(state)!=state_hash or assets(bundle,old['config'])!=m['assets'] or controls(bundle,read_set)!=read_set:raise ValueError('Inputs changed during preparation')
        plan=dict(format='ntbox-profile-preview',version=1,project_id=p['project_id'],run_id=run_id,revision=rev,
                  bundle=str(bundle),before=m['baseline'],assets=m['assets'],state_path=state.relative_to(bundle).as_posix(),state_hash=state_hash,
                  new_identity=new_identity,actions=actions,state_rebase=state_note,read_set=read_set,managed=sorted(staged-{state.relative_to(bundle).as_posix()}))
        (run/'preview.json').write_bytes(json_bytes(plan))
        return dict(preview_id=run_id,changes=actions,state_rebase=state_note,report=str(run/'preview.json'),revision=rev)


def apply(project,bundle,preview_id):
    project,bundle,p,b,data=context(project,bundle);profile=project/'profile'
    if len(preview_id)!=32 or uuid.UUID(hex=preview_id).hex!=preview_id:raise ValueError('Invalid preview ID')
    run=project/'runs'/('profile-'+preview_id);plan=json.loads((run/'preview.json').read_text(encoding='utf-8'))
    if plan['format']!='ntbox-profile-preview' or plan['version']!=1 or plan['project_id']!=p['project_id'] or Path(plan['bundle'])!=bundle:raise ValueError('Preview belongs to another target')
    if (run/'applied.json').exists():raise ValueError('This preview has already been applied')
    state=local(bundle,plan['state_path']);stage=run/'artifacts'
    with guard(project/'.profile.lock'),guard(Path(str(state)+'.lock')):
        require_profile_only(project,bundle,profile)
        if pending(project):raise ValueError('Complete transaction recovery before applying another preview')
        if revision(profile)!=plan['revision'] or controls(bundle,plan['before'])!=plan['before'] or assets(bundle,data['config'])!=plan['assets'] or sha(state)!=plan['state_hash'] or controls(bundle,plan['read_set'])!=plan['read_set']:
            raise ValueError('Профиль, портативка или пользовательское состояние изменились. Подготовьте новый предпросмотр.')
        backup=project/'backups'/('profile-'+preview_id)
        if backup.exists():raise ValueError('Previous apply attempt exists; inspect its recovery report before retrying')
        backup.mkdir(parents=True)
        for action in plan['actions']:
            target=local(bundle,action['path']);source=local(stage,action['path'])
            if sha(target)!=action['before'] or (sha(source) if action['after'] else None)!=action['after']:raise ValueError('Preview files changed')
            if action['before']:
                dest=local(backup,action['path']);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,dest)
                if sha(dest)!=action['before']:raise ValueError('Backup verification failed')
        old_manifest=(profile/'working.json').read_bytes();(backup/'working-manifest.json').write_bytes(old_manifest)
        (backup/'transaction.json').write_bytes(json_bytes(plan))
        done=[];new_manifest=None
        try:
            for action in plan['actions']:
                target=local(bundle,action['path'])
                if sha(target)!=action['before']:raise ValueError('Target changed during apply: '+action['path'])
                if action['after']:atomic(target,local(stage,action['path']).read_bytes())
                elif target.exists():target.unlink()
                done.append(action)
            if revision(profile)!=plan['revision']:raise ValueError('Working sources changed during apply')
            m=manifest(profile);m.update(build_id=plan['new_identity']['build_id'],baseline=controls(bundle,plan['managed']),assets=assets(bundle,load(bundle/'ntbox.toml')['config']))
            new_manifest=json_bytes(m);(backup/'working-manifest.new.json').write_bytes(new_manifest)
            atomic(profile/'working.json',new_manifest)
            (run/'applied.json').write_bytes(json_bytes(dict(success=True,build_id=m['build_id'],backup=str(backup))))
        except Exception:
            try:
                for action in reversed(done):
                    target=local(bundle,action['path'])
                    if sha(target)!=action['after']:raise ValueError('Target changed externally during rollback')
                    if action['before']:atomic(target,local(backup,action['path']).read_bytes())
                    elif target.exists():target.unlink()
                if (profile/'working.json').read_bytes() not in (old_manifest,new_manifest):raise ValueError('Working manifest changed externally')
                atomic(profile/'working.json',old_manifest)
                (run/'rollback.json').write_bytes(json_bytes(dict(success=True)))
            except Exception as rollback:raise RuntimeError('Rollback incomplete; recovery data: '+str(backup)) from rollback
            raise
    return dict(success=True,build_id=plan['new_identity']['build_id'],backup=str(backup),changed_files=len(plan['actions']),profile=status(project,bundle))


def recover(project,bundle,preview_id):
    project=no_links(Path(project).absolute());bundle=no_links(Path(bundle).absolute())
    p=identity(project/'project.json',portable=False);b=identity(bundle/'.ntbox/project.json',portable=True)
    if p['project_id']!=b['project_id']:raise ValueError('Project IDs differ')
    if len(preview_id)!=32 or uuid.UUID(hex=preview_id).hex!=preview_id:raise ValueError('Invalid preview ID')
    backup=project/'backups'/('profile-'+preview_id);run=project/'runs'/('profile-'+preview_id)
    plan=json.loads((backup/'transaction.json').read_text(encoding='utf-8'))
    if plan['project_id']!=p['project_id'] or Path(plan['bundle'])!=bundle or (run/'applied.json').exists():raise ValueError('Not an interrupted transaction for this target')
    with guard(project/'.profile.lock'),guard(Path(str(local(bundle,plan['state_path']))+'.lock')):
        for action in plan['actions']:
            if sha(local(bundle,action['path'])) not in (action['before'],action['after']):raise ValueError('Target changed since interrupted apply; automatic recovery refused')
            if action['before'] and sha(local(backup,action['path']))!=action['before']:raise ValueError('Recovery backup corrupted')
        old=(backup/'working-manifest.json').read_bytes();new_path=backup/'working-manifest.new.json'
        current=(project/'profile/working.json').read_bytes()
        if current!=old and (not new_path.exists() or current!=new_path.read_bytes()):raise ValueError('Working manifest changed since interruption')
        for action in reversed(plan['actions']):
            target=local(bundle,action['path'])
            if action['before']:atomic(target,local(backup,action['path']).read_bytes())
            elif target.exists():target.unlink()
        atomic(project/'profile/working.json',old)
        (run/'rollback.json').write_bytes(json_bytes(dict(success=True,recovered=True)))
    return dict(success=True,profile=status(project,bundle))
