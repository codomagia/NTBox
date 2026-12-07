"""Build a single WPF EXE against installed .NET Framework 4.7.2 references."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def build():
    compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    references=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
    libraries=['mscorlib','System','System.Core','System.Xml','System.Xaml','System.Web.Extensions','System.IO.Compression','WindowsBase','PresentationCore','PresentationFramework']
    if not compiler.is_file() or any(not (references/(n+'.dll')).is_file() for n in libraries):
        raise ValueError('Installed .NET Framework 4 compiler and 4.7.2 targeting pack required; nothing is installed automatically')
    out=ROOT/'artifacts/studio/previous-ui';out.mkdir(parents=True,exist_ok=True)
    target=out/'NTBox Studio UI.exe'
    command=[str(compiler),'/noconfig','/nologo','/target:winexe','/platform:anycpu','/optimize+','/warnaserror+',
        '/nostdlib+','/utf8output','/out:'+str(target),'/win32manifest:'+str(ROOT/'src/management/csharp/app.manifest'),
        '/resource:'+str(ROOT/'src/studio/previous-ui/Main.xaml')+',Main.xaml',
        *['/reference:'+str(references/(name+'.dll')) for name in libraries],
        *[str(ROOT/'src/management/csharp'/name) for name in ('Profile.cs','Support.cs','Operations.cs','projects/ProjectCatalog.cs','projects/WorkspaceSettings.cs')],
        str(ROOT/'src/studio/previous-ui/Studio.cs')]
    subprocess.run(command,check=True)
    report=dict(target_framework='net472',single_executable=True,bytes=target.stat().st_size,
        sha256=hashlib.sha256(target.read_bytes()).hexdigest(),sources=[dict(path=p.relative_to(ROOT).as_posix(),
        sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted([*(ROOT/'src/studio/previous-ui').iterdir(), *(ROOT/'src/management/csharp').rglob('*.cs'), ROOT/'src/management/csharp/app.manifest'])])
    (out/'build-info.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return target


if __name__=='__main__':print(build())
