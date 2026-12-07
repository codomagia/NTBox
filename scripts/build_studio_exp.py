"""Build the separate read-only Studio exp 1.0.0, reusing the common profile parser."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build():
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    references = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
    libraries = ['mscorlib', 'System', 'System.Core', 'System.Xaml', 'System.Web.Extensions',
                 'WindowsBase', 'PresentationCore', 'PresentationFramework', 'System.Xml']
    if not compiler.is_file() or any(not (references / (name + '.dll')).is_file() for name in libraries):
        raise ValueError('Installed .NET Framework compiler and 4.7.2 references required')
    sources = [ROOT / path for path in ('src/management/csharp/Profile.cs', 'src/management/csharp/inspection/BundleInspection.cs',
                                       'src/studio/inspector/Explorer.cs')]
    out = ROOT / 'artifacts/studio/inspector'
    out.mkdir(parents=True, exist_ok=True)
    target = out / 'NTBox Studio exp 1.0.0.exe'
    subprocess.run([str(compiler), '/noconfig', '/nologo', '/target:winexe', '/platform:anycpu',
                    '/optimize+', '/warnaserror+', '/nostdlib+', '/utf8output', '/out:' + str(target),
                    '/win32manifest:' + str(ROOT / 'src/management/csharp/app.manifest'),
                    *['/reference:' + str(references / (name + '.dll')) for name in libraries],
                    *map(str, sources)], check=True)
    report = dict(target_framework='net472', single_executable=True, experimental_version='1.0.0',
                  read_only=True, bytes=target.stat().st_size,
                  sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                  sources=[dict(path=p.relative_to(ROOT).as_posix(),
                                sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sources])
    (out / 'build-info.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return target


if __name__ == '__main__':
    print(build())
