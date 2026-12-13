"""Build NTBox and its authoring tools from this checkout."""
from pathlib import Path
import subprocess
import sys

from build_proxy import build as build_proxy


ROOT = Path(__file__).resolve().parents[1]


def main():
    for script in ('build_managed.py', 'build_metadata.py', 'build_zig.py',
                   'build_studio.py', 'build_studio_exp.py', 'build_studio_projects.py'):
        subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / script)],
                       cwd=ROOT, check=True)
    bootstrap = ROOT / 'src/runtime/bootstrap'
    for arch in ('x86', 'x64'):
        build_proxy(arch)
        build_proxy(arch, definition=bootstrap / 'dwrite.def', dll_name='DWRITE.dll',
                    export_wrapper=bootstrap / 'dwrite.c')
        build_proxy(arch, definition=bootstrap / 'version.def', dll_name='VERSION.dll',
                    export_wrapper=bootstrap / 'version.c')
    build_proxy('x64', definition=bootstrap / 'dwrite.def', dll_name='DWRITE.dll',
                export_wrapper=bootstrap / 'dwrite.c', entry_mode='named-export')
    build_proxy('x64', definition=bootstrap / 'vcruntime140_1.def', dll_name='VCRUNTIME140_1.dll',
                export_wrapper=bootstrap / 'vcruntime140_1.c', entry_mode='named-export')
    build_proxy('x64', definition=bootstrap / 'version.def', dll_name='VERSION.dll',
                export_wrapper=bootstrap / 'version.c', chrome_profile=True)
    build_proxy('x86', definition=bootstrap / 'version.def', dll_name='VERSION.dll',
                export_wrapper=bootstrap / 'version.c', entry_mode='entry')
    subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/build_operations.py')],
                   cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
