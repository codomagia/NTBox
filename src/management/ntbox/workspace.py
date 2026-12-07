"""Development locations. Never imported by the native portable runtime."""
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent


def artifact(name, *, arch=None, root=None):
    """Locate existing build products in a checkout or a self-contained release."""
    base=Path(root or ROOT)
    released=(base/'release.json').is_file()
    paths={
        'native': base/'runtime' if released else base/'artifacts/runtime/native-zig',
        'managed': base/'managed/ntbox_managed.dll' if released else base/'artifacts/runtime/managed/ntbox_managed.dll',
        'metadata': base/'managed/ntbox_metadata.exe' if released else base/'artifacts/management/metadata/ntbox_metadata.exe',
        'studio': base/'NTBox Studio UI.exe' if released else base/'artifacts/studio/previous-ui/NTBox Studio UI.exe',
        'cli': base/'NTBox Studio CLI.exe' if released else base/'artifacts/cli/NTBox Studio CLI.exe',
        'minhook_license': base/'licenses/MinHook.txt' if released else base/'src/runtime/third_party/minhook/LICENSE.txt',
    }
    result=paths[name]
    if arch is not None:
        if name!='native' or arch not in ('x86','x64'):raise ValueError('Invalid artifact architecture')
        result=result/arch
    return result


def locations():
    return dict(development=ROOT,
        laboratory=Path(os.environ.get('NTBOX_LAB_ROOT',ROOT.parent/'Lab')).resolve(),
        portables=Path(os.environ.get('NTBOX_PORTABLES_ROOT',ROOT.parent/'Portables')).resolve())


def require_external(path):
    path=Path(path).resolve()
    if path==ROOT or path.is_relative_to(ROOT):
        raise ValueError('Application resources and portable bundles belong outside the NTBox development repository')
    return path
