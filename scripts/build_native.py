"""Build x86/x64 COW core with installed LLVM; no SDK or host installation."""
import argparse
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build(llvm, arch):
    out = ROOT / 'artifacts/runtime/native' / arch
    out.mkdir(parents=True, exist_ok=True)
    imports = {
        'kernel32': {'GetProcessHeap': 0, 'HeapAlloc': 12, 'HeapFree': 12,
                     'AcquireSRWLockExclusive': 4, 'ReleaseSRWLockExclusive': 4, 'ExitProcess': 4},
        'ntdll': {'RtlUpcaseUnicodeChar': 4},
    }
    libs = []
    for dll, symbols in imports.items():
        definition = out / (dll + '.def')
        definition.write_text('LIBRARY ' + dll + '.dll\nEXPORTS\n' + '\n'.join(
            name + (f'@{size}' if arch == 'x86' else '') for name, size in symbols.items()
        ) + '\n', encoding='ascii')
        lib = out / (dll + '.lib')
        command = [str(llvm / 'llvm-dlltool.exe'), '-m', 'i386' if arch == 'x86' else 'i386:x86-64',
                   '-d', str(definition), '-l', str(lib)]
        if arch == 'x86':
            command.append('-k')
        subprocess.run(command, check=True)
        libs.append(str(lib))
    common = [str(llvm / 'clang.exe'), '-target', 'i686-pc-windows-msvc' if arch == 'x86' else 'x86_64-pc-windows-msvc',
              '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-builtin',
              '-fno-stack-protector', '-I', str(ROOT / 'src/runtime/kernel')]
    obj = out / 'registry.obj'
    subprocess.run(common + ['-c', str(ROOT / 'src/runtime/kernel/registry.c'), '-o', str(obj)], check=True)
    link = [str(llvm / 'lld-link.exe'), '/nodefaultlib', '/machine:' + arch, '/dynamicbase', '/nxcompat']
    subprocess.run(link + ['/dll', '/noentry', '/out:' + str(out / 'ntbox_registry.dll'), str(obj)] + libs, check=True)
    smoke = out / 'smoke.obj'
    subprocess.run(common + ['-c', str(ROOT / 'tests/runtime/integration/smoke.c'), '-o', str(smoke)], check=True)
    exe = out / 'smoke.exe'
    subprocess.run(link + ['/subsystem:console', '/entry:smoke_entry', '/out:' + str(exe),
                          str(smoke), str(obj)] + libs, check=True)
    subprocess.run([str(exe)], check=True, timeout=15)
    print(f'{arch}: built DLL and native smoke PASS', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--llvm', type=Path)
    args = parser.parse_args()
    clang = shutil.which('clang')
    llvm = args.llvm or (Path(clang).parent if clang else Path('C:/Program Files/LLVM/bin'))
    for arch in ('x86', 'x64'):
        build(llvm, arch)
