"""Build standalone NTBox Studio CLI.exe and a small runtime update kit; no application payload."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def build(kit=False):
    compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    references=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
    libraries=['mscorlib','System','System.Core','System.Web.Extensions','System.IO.Compression']
    if not compiler.is_file() or any(not (references/(name+'.dll')).is_file() for name in libraries):
        raise ValueError('Installed .NET Framework compiler and 4.7.2 targeting pack required')
    folder=ROOT/'artifacts/cli';folder.mkdir(parents=True,exist_ok=True);target=folder/'NTBox Studio CLI.exe'
    subprocess.run([str(compiler),'/noconfig','/nologo','/target:exe','/platform:anycpu','/optimize+',
        '/warnaserror+','/nostdlib+','/utf8output','/out:'+str(target),
        '/win32manifest:'+str(ROOT/'src/management/csharp/app.manifest'),
        *['/reference:'+str(references/(name+'.dll')) for name in libraries],
        *[str(ROOT/'src/management/csharp'/name) for name in ('Profile.cs','Support.cs','Operations.cs','projects/ProjectCatalog.cs','projects/WorkspaceSettings.cs')],
        str(ROOT/'src/cli/CommandProgram.cs')],check=True)
    if kit:
        for arch in ('x86','x64'):
            out=folder/'runtime'/arch;out.mkdir(parents=True,exist_ok=True)
            for name in ('Start.exe','ntbox_runtime.dll','ntbox_broker.exe'):
                shutil.copy2(ROOT/'artifacts/runtime/native-zig'/arch/name,out/name)
        (folder/'managed').mkdir(exist_ok=True)
        shutil.copy2(ROOT/'artifacts/runtime/managed/ntbox_managed.dll',folder/'managed/ntbox_managed.dll')
        shutil.copy2(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe',folder/'NTBox Studio UI.exe')
        for arch in ('x86','x64'):
            for mode in ('','named-export'):
                for name in (('DWRITE.dll',) if mode else ('DWRITE.dll','MSIMG32.dll','VERSION.dll')):
                    source=ROOT/('artifacts/runtime/proxy-'+arch)/mode/name
                    if source.is_file():
                        adapter_target=folder/('proxy-'+arch)/mode/name;adapter_target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,adapter_target)
        source=ROOT/'artifacts/runtime/proxy-x64/chrome-profile/VERSION.dll'
        if source.is_file():
            adapter_target=folder/'proxy-x64/chrome-profile/VERSION.dll'
            adapter_target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,adapter_target)
        for arch in ('x86','x64'):
            source=ROOT/('artifacts/runtime/proxy-'+arch)/'entry/VERSION.dll'
            if source.is_file():
                adapter_target=folder/('proxy-'+arch)/'entry/VERSION.dll';adapter_target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,adapter_target)
        (folder/'licenses').mkdir(exist_ok=True)
        shutil.copy2(ROOT/'src/runtime/third_party/minhook/LICENSE.txt',folder/'licenses/MinHook.txt')
    (folder/'build-info.json').write_text(json.dumps(dict(target_framework='net472',protocol_version=1,
        sha256=hashlib.sha256(target.read_bytes()).hexdigest(),update_kit=kit),indent=2),encoding='utf-8')
    return target


if __name__=='__main__':print(build(kit=True))
