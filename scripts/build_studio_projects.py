"""Build the separate project-oriented Studio experiment and its headless entry."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build():
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    references = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.7.2'
    common = ['mscorlib', 'System', 'System.Core', 'System.Web.Extensions']
    wpf = ['System.Xaml', 'WindowsBase', 'PresentationCore', 'PresentationFramework', 'System.Xml', 'System.Windows.Forms', 'System.Drawing']
    if not compiler.is_file() or any(not (references / (n + '.dll')).is_file() for n in common + wpf):
        raise ValueError('Installed .NET Framework compiler and 4.7.2 references required')
    out = ROOT / 'artifacts/studio/wizard'
    out.mkdir(parents=True, exist_ok=True)
    shared = [ROOT / 'src/management/csharp/projects' / n for n in ('ProjectCatalog.cs', 'CatalogCommand.cs', 'WorkingProfile.cs', 'WorkspaceSettings.cs', 'ConnectedPortable.cs', 'ProjectMaterials.cs')]
    shared += [ROOT / 'src/management/csharp/Profile.cs', ROOT / 'src/management/csharp/inspection/BundleInspection.cs']
    artifacts = []
    for label, target_type, entry, extra in (
        ('NTBox Studio exp 2.0.0.exe', 'winexe', 'src/studio/wizard/ProjectsWindow.cs', wpf),
        ('NTBox Projects CLI.exe', 'exe', 'src/cli/ProjectProgram.cs', []),
    ):
        target = (out if target_type == "winexe" else ROOT / "artifacts/cli") / label
        target.parent.mkdir(parents=True, exist_ok=True)
        sources = shared + [ROOT / entry]
        if target_type == "winexe":
            sources += [ROOT / "src/studio/wizard" / name for name in ("WizardWindow.cs", "ProfileEditor.cs", "CompactSettings.cs", "LightStyles.cs", "RoleNavigation.cs", "CompositionEditor.cs", "PortableInspection.cs", "MaterialsEditor.cs")]
        subprocess.run([str(compiler), '/noconfig', '/nologo', '/target:' + target_type,
                        '/platform:anycpu', '/optimize+', '/warnaserror+', '/nostdlib+', '/utf8output',
                        '/out:' + str(target), '/win32manifest:' + str(ROOT / 'src/management/csharp/app.manifest'),
                        *['/reference:' + str(references / (n + '.dll')) for n in common + extra],
                        *map(str, sources)], check=True)
        artifacts.append(dict(path=target.relative_to(ROOT).as_posix(), bytes=target.stat().st_size,
                              sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                              sources=[dict(path=p.relative_to(ROOT).as_posix(), sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sources]))
    (out / 'build-info.json').write_text(json.dumps(dict(version='2.0.0', experimental=True,
        target_framework='net472', artifacts=artifacts), indent=2), encoding='utf-8')
    return out / 'NTBox Studio exp 2.0.0.exe'


if __name__ == '__main__':
    print(build())
