"""Assemble an immutable Studio release from existing build products.

Requires an explicit existing x64 CPython home; installs/downloads nothing.
Use --preview for a local Windows kit and ZIP in artifacts/windows-x64.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src/management'))
from ntbox.workspace import require_external


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inventory(root):
    return [dict(path=p.relative_to(root).as_posix(),bytes=p.stat().st_size,sha256=digest(p))
            for p in sorted(root.rglob('*')) if p.is_file() and p.relative_to(root).as_posix() not in ('release.json','SHA256SUMS.txt')]


def verify(root):
    root=Path(root).resolve();manifest=json.loads((root/'release.json').read_text(encoding='utf-8'))
    if manifest.get('format')!='ntbox-studio-release' or manifest.get('format_version')!=1:
        raise ValueError('Unsupported release manifest')
    actual=inventory(root)
    if actual!=manifest['files']:raise ValueError('Release files differ from the manifest')
    sums=''.join(item['sha256']+'  '+item['path']+'\n' for item in actual)
    sums+=digest(root/'release.json')+'  release.json\n'
    if (root/'SHA256SUMS.txt').read_text(encoding='utf-8')!=sums:raise ValueError('Checksum list differs')
    return manifest


def build(version,python_home,destination=None,*,allow_dirty=False,preview=False):
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?',version):raise ValueError('Invalid release version')
    if preview:
        if destination is not None or allow_dirty:
            raise ValueError('Preview uses a fixed local destination and requires a clean checkout')
        target=ROOT/'artifacts/windows-x64'/('NTBox Studio '+version)
        if target.resolve()!=target:
            raise ValueError('Preview destination must not use a linked directory')
    else:
        target=require_external(destination or ROOT.parent/'Releases'/('NTBox Studio '+version))
    if target.exists():raise ValueError('Release already exists; choose a new version/destination')
    status=subprocess.check_output(['git','status','--porcelain','--untracked-files=all'],cwd=ROOT,text=True)
    dirty=bool(status.strip())
    if dirty and not allow_dirty:raise ValueError('Commit the source changes before publishing a release')
    if allow_dirty and any(p.casefold()=='releases' for p in target.parts):
        raise ValueError('Development snapshots must not be published into Releases')
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    python_home=Path(python_home).resolve()
    python=python_home/'python.exe'
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    info=json.loads(subprocess.check_output([str(python),'-I','-B','-c',
        'import sys,struct,json;print(json.dumps(dict(version=list(sys.version_info[:3]),bits=struct.calcsize("P")*8)))'],
        text=True,creationflags=flags))
    if info['version'][:2] not in ([3,11],[3,12],[3,13]) or info['bits']!=64:
        raise ValueError('An existing x64 CPython 3.11-3.13 home is required')
    tag='python'+''.join(map(str,info['version'][:2]))
    for required in (tag+'.dll','DLLs','Lib','LICENSE.txt'):
        if not (python_home/required).exists():raise ValueError('Incomplete Python home: '+required)
    target.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix='.ntbox-building-',dir=target.parent)).resolve()
    sources=[]
    def copy(source,relative):
        source=Path(source)
        if not source.is_file() or source.is_symlink():raise ValueError('Missing/linked release input: '+str(source))
        output=stage/relative;output.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,output)
        sources.append(dict(path=relative,source_sha256=digest(source)))
    try:
        copy(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe','NTBox Studio UI.exe')
        copy(ROOT/'artifacts/cli/NTBox Studio CLI.exe','NTBox Studio CLI.exe')
        copy(ROOT/'artifacts/studio/wizard/NTBox Studio.exe','NTBox Studio.exe')
        copy(ROOT/'artifacts/cli/NTBox Projects CLI.exe','NTBox Projects CLI.exe')
        copy(ROOT/'docs/management/WORKING_PROFILE.md','Working profile.md')
        copy(ROOT/'docs/management/PREPARATION.md','Preparation.md')
        copy(ROOT/'docs/management/DEPENDENCIES.md','DEPENDENCIES.md')
        copy(ROOT/'docs/management/COMPOSITION.md','COMPOSITION.md')
        copy(ROOT/'artifacts/studio/inspector/NTBox Inspector.exe','Inspector/NTBox Inspector.exe')
        for arch in ('x86','x64'):
            for name in ('Start.exe','ntbox_runtime.dll','ntbox_broker.exe'):
                copy(ROOT/'artifacts/runtime/native-zig'/arch/name,'runtime/'+arch+'/'+name)
            for mode in ('','named-export'):
                for name in (('DWRITE.dll',) if mode else ('DWRITE.dll','MSIMG32.dll','VERSION.dll')):
                    source=ROOT/('artifacts/runtime/proxy-'+arch)/mode/name
                    if source.is_file():copy(source,'proxy-'+arch+'/'+(mode+'/' if mode else '')+name)
        source=ROOT/'artifacts/runtime/proxy-x64/chrome-profile/VERSION.dll'
        if source.is_file():copy(source,'proxy-x64/chrome-profile/VERSION.dll')
        for arch in ('x86','x64'):
            source=ROOT/('artifacts/runtime/proxy-'+arch)/'entry/VERSION.dll'
            if source.is_file():copy(source,'proxy-'+arch+'/entry/VERSION.dll')
        copy(ROOT/'artifacts/runtime/managed/ntbox_managed.dll','managed/ntbox_managed.dll')
        copy(ROOT/'artifacts/management/metadata/ntbox_metadata.exe','managed/ntbox_metadata.exe')
        copy(ROOT/'src/runtime/third_party/minhook/LICENSE.txt','licenses/MinHook.txt')
        copy(python_home/'LICENSE.txt','licenses/Python.txt')
        for directory in ('ntbox','tools'):
            for source in sorted((ROOT/'src/management'/directory).glob('*.py')):
                if source.name in ('build_metadata.py','test_all.py'):continue
                copy(source,'backend/'+directory+'/'+source.name)
        for name in ('python.exe','pythonw.exe','python3.dll',tag+'.dll','vcruntime140.dll','vcruntime140_1.dll'):
            if (python_home/name).is_file():copy(python_home/name,'python/'+name)
        for source in sorted((python_home/'DLLs').iterdir()):
            if source.suffix.lower() in ('.dll','.pyd') and 'test' not in source.stem.lower() and source.stem!='_tkinter':
                copy(source,'python/DLLs/'+source.name)
        with zipfile.ZipFile(stage/('python/'+tag+'.zip'),'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
            for source in sorted((python_home/'Lib').rglob('*')):
                relative=source.relative_to(python_home/'Lib')
                if source.is_file() and source.suffix=='.py' and not any(p in relative.parts for p in (
                    'site-packages','__pycache__','test','tests','idlelib','tkinter','turtledemo','ensurepip','venv')):
                    archive.write(source,relative.as_posix())
        (stage/('python/'+tag+'._pth')).write_text(tag+'.zip\n.\nDLLs\n../backend\n',encoding='utf-8')
        for source in sorted((ROOT/'examples/minimal').rglob('*')):
            if source.is_file():copy(source,'templates/minimal/'+source.relative_to(ROOT/'examples/minimal').as_posix())
        (stage/'README.txt').write_text('''NTBox Studio VERSION

Мастер создания портативки: NTBox Studio.exe.
Проекты, подготовка и рабочий профиль для ИИ: NTBox Projects CLI.exe.
Прежние операции подготовки: NTBox Studio CLI.exe.
Прежний интерфейс подготовки сохранён как NTBox Studio UI.exe.
Канал experimental: это рабочий комплект разработки, не стабильный публичный релиз.
Требуются Windows x64 и .NET Framework 4.7.2 или новее. Python, backend,
runtime x86/x64, CLR bootstrap, metadata reader и лицензии включены.
Устанавливать Python, Git, Zig или открывать исходники для подготовки не нужно.
Отдельный просмотрщик находится в Inspector. Минимальный шаблон — templates/minimal.

Папки runtime, managed, backend и python — части единого комплекта, не удалять.
Для CLI подготовка автоматически выбирает включённый backend и Python;
--backend и --python позволяют явно переопределить выбор.
Проверить файлы: SHA256SUMS.txt. Версия, Git-коммит и состав: release.json.
Не храните программы/трейсы/пользовательское состояние внутри выпуска.
Новая сборка выпуска получает новую папку; прежняя версия не перезаписывается.
Мастер: снимок до, обычная установка, снимок после, отбор, новый комплект.
Завершение установки подтверждается явно; трейс добавляется из Procmon CSV.
Подробности, headless-команды и ограничения: Preparation.md.
Дополнительные команды редактора профиля: Working profile.md.
Полный комплект Studio не означает автоматическую готовность любого приложения:
его профиль, ресурсы и функциональные сценарии проверяются отдельно.
'''.replace('VERSION',version),encoding='utf-8-sig')
        manifest=dict(format='ntbox-studio-release',format_version=1,version=version,
            channel='experimental',stable_public_release=False,
            entry_points=dict(studio='NTBox Studio.exe',projects_cli='NTBox Projects CLI.exe',
                              operations_cli='NTBox Studio CLI.exe',previous_studio='NTBox Studio UI.exe'),
            source_commit=commit,source_dirty=dirty,created_utc=datetime.now(timezone.utc).isoformat(),
            python=dict(version='.'.join(map(str,info['version'])),architecture='x64',source='explicit existing CPython home',
                        executable_sha256=digest(python)),
            requirements=['Windows x64','.NET Framework >=4.7.2'],files=inventory(stage),inputs=sources)
        (stage/'release.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        sums=''.join(item['sha256']+'  '+item['path']+'\n' for item in manifest['files'])
        (stage/'SHA256SUMS.txt').write_text(sums+digest(stage/'release.json')+'  release.json\n',encoding='utf-8')
        verify(stage)
        if target.exists():raise ValueError('Release destination appeared during build')
        os.rename(stage,target)
        return dict(directory=str(target),version=version,source_commit=commit,files=len(manifest['files']),
                    bytes=sum(f['bytes'] for f in manifest['files']),source_dirty=dirty)
    finally:
        if stage.exists():
            if not stage.is_relative_to(target.parent.resolve()) or not stage.name.startswith('.ntbox-building-'):
                raise ValueError('Unsafe build staging cleanup')
            shutil.rmtree(stage)


def preview_zip(version, python_home):
    folder = ROOT / 'artifacts/windows-x64'
    archive = folder / ('NTBox-Studio-' + version + '-windows-x64.zip')
    if not archive.resolve().is_relative_to(folder) or archive.exists():
        raise ValueError('Invalid or existing preview ZIP destination')
    result = build(version, python_home, preview=True)
    kit = Path(result['directory'])
    with tempfile.NamedTemporaryFile(dir=folder, suffix='.zip', delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as output:
            for path in sorted(kit.rglob('*')):
                if path.is_file():
                    output.write(path, path.relative_to(folder).as_posix())
        with zipfile.ZipFile(temporary) as output:
            if output.testzip() is not None:
                raise ValueError('Invalid preview archive')
        temporary.rename(archive)
    finally:
        temporary.unlink(missing_ok=True)
    return dict(result, zip=str(archive), zip_sha256=digest(archive))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version')
    parser.add_argument('--python-home',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--allow-dirty',action='store_true')
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--verify',type=Path)
    args=parser.parse_args()
    if args.verify:
        manifest=verify(args.verify);print(json.dumps(dict(version=manifest['version'],files=len(manifest['files']),verified=True)))
    else:
        if not args.version or not args.python_home:parser.error('--version and --python-home are required')
        if args.preview and (args.output or args.allow_dirty):
            parser.error('--preview cannot be combined with --output or --allow-dirty')
        result = (preview_zip(args.version, args.python_home) if args.preview else
                  build(args.version,args.python_home,args.output,allow_dirty=args.allow_dirty))
        print(json.dumps(result,indent=2))
