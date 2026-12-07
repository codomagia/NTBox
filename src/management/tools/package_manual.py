"""Create a fresh portable preview for manual testing, without development history."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load, local
from ntbox.workspace import require_external
from tools.package_lifecycle import package


INSTRUCTIONS = """NTBox — комплект для проверки приложения

Запуск: дважды щёлкните Start.exe. Python и Zig для запуска не нужны.
Запускайте приложение через Start.exe, чтобы подключить NTBox.
Файлы и дополнительные аргументы можно передать Start.exe при запуске.
Если в комплект включён образец проекта/документа, он находится в Projects.
Проверяйте нужные вам функции приложения и сохранение данных на копиях.
Успешный запуск сам по себе не доказывает переносимость всех сценариев.

{state} — изменяемые настройки и виртуальный реестр; сохраняйте эти данные.
{logs} — журналы диагностики, если она включена в профиле.
.ntbox — подготовленные планы, runtime и отчёты.
ntbox.toml — исходные правила; после изменения нужна пересборка планов.
build-info.json — происхождение и контрольные суммы на момент упаковки.

Переносите всю папку после закрытия приложения. Системные зависимости Windows используются с хоста.
Изоляция относится к выбранным правилам профиля. Полноту переноса и работу на
другом компьютере проверяйте отдельно. Журналы могут содержать личные данные.
При проблеме сохраните описание действий, сообщение ошибки и .ntbox/reports.
"""


def create(config, destination, *, arch='x86', project=None, project_file=None, allow_unresolved_paths=False, configuration=None, resource_overrides=None,extra_files=None,expected_files=None):
    destination=require_external(destination)
    config = Path(config).resolve()
    resource_overrides = resource_overrides or {}
    bundle = load(config,check_files=not resource_overrides)
    if set(resource_overrides) - {'snapshot','path_rules'}: raise ValueError('Unsupported resource override')
    if resource_overrides and configuration is None: raise ValueError('Prepared configuration required for overrides')
    for path in resource_overrides.values():
        if not Path(path).is_file(): raise ValueError('Missing prepared resource')
    if resource_overrides:
        for name in ('payload','snapshot','path_rules','executable','working_directory'):
            if name not in resource_overrides and not bundle['paths'][name].exists():
                raise ValueError('Missing source resource: '+name)
    source = bundle['root']
    from ntbox.project_identity import for_output, write_new, read as read_identity
    output_identity=for_output(source,bundle['config']['application']['id'],project_file)
    if configuration is not None:
        # Prepared profiles may select different payload/application resources.
        # Resolve every copied input against the source, never the draft folder.
        paths={name:local(source,value) for name,value in configuration['storage'].items()}
        paths.update({name:local(source,configuration['registry'][name]) for name in ('snapshot','path_rules')})
        paths.update({name:local(source,configuration['application'][name]) for name in ('executable','working_directory')})
        bundle=dict(bundle,config=configuration,paths=paths)
    destination = Path(destination).resolve()
    if bundle['config']['application']['mode'] != 'portable':
        raise ValueError('Manual preview requires a portable profile')
    if destination.exists():
        raise ValueError('Destination already exists; refusing to overwrite user state or projects')
    if source.is_relative_to(destination):
        raise ValueError('Destination overlaps the source root')
    project = Path(project).resolve() if project else None
    if project and not project.is_file():
        raise ValueError('Missing sample project')
    sources = [bundle['paths'][name] for name in ('payload', 'snapshot', 'path_rules', 'executable', 'working_directory') if name not in resource_overrides]
    for entry in (configuration if configuration is not None else bundle['config']).get('com', {}).get('classes', []):
        sources.append(source / entry['server'])
        sources.extend(source / p for p in entry.get('managed', {}).get('dependencies', []))
    if bundle['config']['application'].get('bootstrap','launcher') in ('export-proxy','named-export'):
        sources.append(local(source,bundle['config']['application']['bootstrap_dll']))
        if bundle['config']['application'].get('bootstrap')=='named-export':
            sources.append(local(source,bundle['config']['application']['bootstrap_module']))
    # Build the complete copy plan before creating the output. Never follow links.
    files = {}; directories = set()
    for resource in sources:
        if destination.is_relative_to(resource):
            raise ValueError('Destination overlaps an application resource')
        for path in ([resource] + list(resource.rglob('*')) if resource.is_dir() else [resource]):
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise ValueError('Linked application resources are not supported')
            relative=path.relative_to(source)
            if any(path==bundle['paths'][name] or path.is_relative_to(bundle['paths'][name]) for name in ('state','logs')):continue
            if resource==source and relative.parts and (relative.parts[0]=='.ntbox' or relative.as_posix() in ('ntbox.toml','build-info.json','READ ME.txt','NTBox Studio UI.exe','NTBox Studio CLI.exe') or (relative.as_posix()=='Start.exe' and (source/'.ntbox/launch.bin').exists())):continue
            if path.is_file():
                files[path.relative_to(source)] = path
            elif path.is_dir() and path.is_relative_to(bundle['paths']['payload']):
                directories.add(relative)
    prepared=[]
    for item in extra_files or []:
        from ntbox.capture_export import no_reparse,digest
        input_path=Path(item['path']);no_reparse(input_path)
        target=local(source,item['target'])
        if not target.is_relative_to(bundle['paths']['payload']) or any(target==bundle['paths'][name] or target.is_relative_to(bundle['paths'][name]) for name in ('state','logs')):raise ValueError('Prepared file must target immutable payload')
        if target in (bundle['paths'][name] for name in ('executable','snapshot','path_rules')):raise ValueError('Prepared files cannot replace application/profile control files')
        if digest(input_path)!=item['sha256']:raise ValueError('Prepared file hash mismatch')
        prepared.append((target.relative_to(source),input_path,item['sha256']))
    expectations=[];overridden={r for r,_,_ in prepared}
    for item in expected_files or []:
        from ntbox.capture_export import digest
        target=local(source,item['target'])
        if not target.is_relative_to(bundle['paths']['payload']):raise ValueError('Expected captured file must be in payload')
        relative=target.relative_to(source)
        if relative not in overridden and (not target.is_file() or digest(target)!=item['sha256']):raise ValueError('Source payload changed since captured draft creation')
        expectations.append((relative,item['sha256']))
    destination.mkdir(parents=True)
    for relative in sorted(directories):
        (destination/relative).mkdir(parents=True,exist_ok=True)
    for relative, path in sorted(files.items()):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    if configuration is None:
        shutil.copy2(config, destination / 'ntbox.toml')
    else:
        from ntbox.profile_preparation import dumps_config
        (destination / 'ntbox.toml').write_text(dumps_config(configuration), encoding='utf-8')
    for name, source_path in resource_overrides.items():
        target = local(destination, configuration['registry'][name if name=='snapshot' else 'path_rules'])
        if target.exists(): raise ValueError('Prepared resource overlaps a copied resource')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target)
    for relative,input_path,expected_hash in prepared:
        target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(input_path,target)
        if digest(target)!=expected_hash:raise ValueError('Prepared file changed during copy')
    for relative,expected_hash in expectations:
        if digest(destination/relative)!=expected_hash:raise ValueError('Captured payload changed during packaging')
    package(destination / 'ntbox.toml', arch, allow_unresolved_paths=allow_unresolved_paths,project_identity=output_identity)
    identity_path=destination/'.ntbox/project.json'
    if not identity_path.exists():write_new(identity_path,output_identity,portable=True)
    elif read_identity(identity_path,portable=True)!=output_identity:raise ValueError('Packaged identity differs from requested project')
    if project:
        samples = destination / 'Projects'
        samples.mkdir(exist_ok=True)
        shutil.copy2(project, samples / project.name)
    if bundle['config']['application'].get('bootstrap','launcher') in ('export-proxy','named-export'):
        (destination/'READ ME.txt').write_text('Direct DLL bootstrap. Launch the original executable: '+bundle['config']['application']['executable']+'\nArguments must be supplied to that executable. The profile selects the activation point; validate earlier accesses and process coverage.\n',encoding='utf-8-sig')
    else:
        (destination / 'READ ME.txt').write_text(INSTRUCTIONS.format(**bundle['config']['storage']), encoding='utf-8-sig')
    release_path=ROOT/'release.json'
    release=json.loads(release_path.read_text(encoding='utf-8')) if release_path.is_file() else None
    if release:
        source_commit=release['source_commit'];source_dirty=bool(release['source_dirty'])
    else:
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True)
        status = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, capture_output=True, text=True)
        source_commit=revision.stdout.strip() if revision.returncode==0 else None
        source_dirty=bool(status.stdout.strip()) if status.returncode==0 else None
    inventory = []
    for path in sorted(destination.rglob('*')):
        if path.is_file():
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            inventory.append(dict(path=path.relative_to(destination).as_posix(), bytes=path.stat().st_size, sha256=digest))
    report = dict(format='ntbox-manual-preview', version=1, architecture=arch,
                  project_id=output_identity['project_id'],build_id=output_identity['build_id'],
                  source_commit=source_commit,source_dirty=source_dirty,source_release=release['version'] if release else None,
                  fresh_state=True, files=inventory, total_bytes=sum(f['bytes'] for f in inventory))
    (destination / 'build-info.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--arch', choices=['x86', 'x64'], default='x86')
    parser.add_argument('--project', type=Path)
    parser.add_argument('--project-file', type=Path, help='Current Lab project.json')
    parser.add_argument('--allow-unresolved-paths', action='store_true')
    args = parser.parse_args()
    result = create(args.config, args.destination, arch=args.arch, project=args.project,project_file=args.project_file,
                    allow_unresolved_paths=args.allow_unresolved_paths)
    print(json.dumps(dict(destination=str(args.destination.resolve()), files=len(result['files']), bytes=result['total_bytes'])))
