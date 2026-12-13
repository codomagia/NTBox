"""Pinned Zig build; no LLVM/Visual Studio installation required."""
import json
from pathlib import Path
import subprocess
import os
import sys

from build_environment import configure_zig_cache
from fetch_minhook import VENDOR, lock, verify_source

ROOT = Path(__file__).resolve().parents[1]

VERSION = '0.17.0'


def main():
    try:
        verify_source(VENDOR, lock()['files'])
    except ValueError as error:
        raise SystemExit(f'{error}. Run python -B scripts/fetch_minhook.py first.') from error
    configure_zig_cache(ROOT)
    actual = subprocess.check_output(['zig', 'version'], text=True).strip()
    if actual != VERSION:
        raise SystemExit(f'Expected Zig {VERSION}, found {actual}')
    for arch, target in [('x86', 'x86-windows-gnu'), ('x64', 'x86_64-windows-gnu')]:
        out = ROOT / 'artifacts/runtime/native-zig' / arch
        out.mkdir(parents=True, exist_ok=True)
        common = ['zig', 'cc', '-target', target, '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                  '-ffreestanding', '-fno-builtin', '-fno-stack-protector', '-nostdlib',
                  '-I', str(ROOT/'src/runtime/kernel'), str(ROOT/'src/runtime/kernel/registry.c')]
        entry = 'DllMain@12' if arch == 'x86' else 'DllMain'
        subprocess.run(common + [str(ROOT/'src/runtime/kernel/dll_entry.c'), '-shared', '-Wl,--entry,'+entry,
                       '-lkernel32', '-lntdll', '-o', str(out/'ntbox_registry.dll')], check=True)
        entry = 'smoke_entry'
        subprocess.run(common + [str(ROOT/'tests/runtime/integration/smoke.c'), '-Wl,--entry,'+entry,
                       '-lkernel32', '-lntdll', '-o', str(out/'smoke.exe')], check=True)
        subprocess.run([str(out/'smoke.exe')], check=True, timeout=15)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-municode','-I',str(ROOT/'src/runtime/kernel'),str(ROOT/'src/runtime/kernel/registry.c'),
            str(ROOT/'src/runtime/kernel/state.c'),str(ROOT/'src/runtime/broker/broker.c'),
            '-lntdll','-ladvapi32','-o',str(out/'ntbox_broker.exe')],check=True)
        (out/'toolchain.json').write_text(json.dumps({'zig':actual, 'target':target},indent=2)+'\n')
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-municode','-I',str(ROOT/'src/runtime/ipc'),str(ROOT/'src/runtime/ipc/client.c'),
            str(ROOT/'tests/runtime/integration/client_smoke.c'),'-o',str(out/'client_smoke.exe')],check=True)
        minhook=[]
        for source in ('buffer.c','hook.c','trampoline.c','hde/hde32.c' if arch=='x86' else 'hde/hde64.c'):
            obj=out/('minhook-'+Path(source).stem+'.o')
            subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
                '-Wno-unused-parameter','-c',str(ROOT/'src/runtime/third_party/minhook/src'/source),'-o',str(obj)],check=True)
            minhook.append(str(obj))
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-shared','-I',str(ROOT/'src/runtime/ipc'),'-I',str(ROOT/'src/runtime/launcher'),str(ROOT/'src/runtime/ipc/client.c'),
            '-I',str(ROOT/'src/runtime/third_party/minhook/include'),
            *minhook,
            str(ROOT/'src/runtime/runtime/registry_early.c'),
            str(ROOT/'src/runtime/runtime/registry_providers.c'),
            str(ROOT/'src/runtime/runtime/registry_win32.c'),str(ROOT/'src/runtime/runtime/modules.c'),
            str(ROOT/'src/runtime/runtime/registry_native.c'),
            str(ROOT/'src/runtime/runtime/registry_ansi.c'),
            str(ROOT/'src/runtime/runtime/com.c'),
            str(ROOT/'src/runtime/runtime/managed.c'),
            str(ROOT/'src/runtime/runtime/files.c'),
            str(ROOT/'src/runtime/runtime/files_ansi.c'),str(ROOT/'src/runtime/runtime/files_native.c'),
            str(ROOT/'src/runtime/runtime/file_trace.c'),
            str(ROOT/'src/runtime/runtime/shell.c'),
            str(ROOT/'src/runtime/runtime/credentials.c'),
            str(ROOT/'src/runtime/runtime/state_access.c'),
            str(ROOT/'src/runtime/runtime/process.c'),str(ROOT/'src/runtime/launcher/inject.c'),
            '-ladvapi32','-lpsapi','-lole32','-luser32','-lshell32','-o',str(out/'ntbox_runtime.dll')],check=True)
        for name in ('startup_plugin','late_plugin'):
            subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
                '-shared',str(ROOT/'tests/runtime/integration/registry_plugin.c'),'-ladvapi32',
                '-Wl,--out-implib,'+str(out/(name+'.lib')),'-o',str(out/(name+'.dll'))],check=True)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-shared',str(ROOT/'tests/runtime/integration/early_registry_plugin.c'),'-ladvapi32',
            '-o',str(out/'early_registry_plugin.dll')],check=True)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-shared',str(ROOT/'tests/runtime/integration/fake_provider.c'),'-o',str(out/'fake_provider.dll')],check=True)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-shared',str(ROOT/'tests/runtime/integration/com_dependency.c'),
            '-Wl,--out-implib,'+str(out/'com_dependency.lib'),'-o',str(out/'com_dependency.dll')],check=True)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-shared',str(ROOT/'tests/runtime/integration/com_server.c'),str(ROOT/'tests/runtime/integration/com_server.def'),'-ladvapi32','-luuid',
            str(out/'com_dependency.lib'),'-o',str(out/'com_server.dll')],check=True)
        for source,name,libs in [('src/runtime/launcher/start.c','Start.exe',['-lbcrypt','-lpsapi','-lshell32','-luser32','-Wl,--subsystem,windows']),
                                 ('tests/runtime/integration/lifecycle_app.c','lifecycle_app.exe',[]),
                                 ('tests/runtime/integration/registry_app.c','registry_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/credential_app.c','credential_app.exe',['-ladvapi32','-lversion']),
                                 ('tests/runtime/integration/state_access_app.c','state_access_app.exe',['-lversion']),
                                 ('tests/runtime/integration/predefined_registry_app.c','predefined_registry_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/early_registry_app.c','early_registry_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/provider_registry_app.c','provider_registry_app.exe',['-ladvapi32','-loleaut32','-luuid']),
                                 ('tests/runtime/integration/registry_info_app.c','registry_info_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/com_app.c','com_app.exe',['-ladvapi32','-lole32','-luuid']),
                                 ('tests/runtime/integration/managed_app.c','managed_app.exe',['-ladvapi32','-lole32','-luuid']),
                                 ('tests/runtime/integration/capture_app.c','capture_app.exe',['-ladvapi32','-lole32','-luuid']),
                                 ('tests/runtime/integration/ansi_registry_app.c','ansi_registry_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/native_registry_app.c','native_registry_app.exe',['-ladvapi32','-lntdll']),
                                 ('tests/runtime/integration/process_app.c','process_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/process_policy_app.c','process_policy_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/shell_app.c','shell_app.exe',['-ladvapi32','-luser32','-lshell32','-lole32']),
                                 ('tests/runtime/integration/relaunch_app.c','relaunch_app.exe',['-ladvapi32','-luser32']),
                                 ('tests/runtime/integration/profile_app.c','profile_app.exe',['-ladvapi32']),
                                 ('tests/runtime/integration/files_app.c','files_app.exe',[]),
                                 ('tests/runtime/integration/ansi_files_app.c','ansi_files_app.exe',[]),
                                 ('tests/runtime/integration/native_files_app.c','native_files_app.exe',['-lntdll']),
                                 ('tests/runtime/integration/modules_app.c','modules_app.exe',[str(out/'startup_plugin.lib'),'-ladvapi32'])]:
            subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
                '-municode','-I',str(ROOT/'src/runtime/ipc'),'-I',str(ROOT/'src/runtime/runtime'),str(ROOT/'src/runtime/ipc/client.c'),
                str(ROOT/source),*([str(ROOT/'src/runtime/launcher/inject.c')] if name=='Start.exe' else []),
                *libs,'-o',str(out/name)],check=True)
        print(f'Zig {actual} {arch}: smoke PASS', flush=True)
        subprocess.run(['zig','cc','-target',target,'-std=c11','-O1','-Wall','-Wextra','-Werror',
            '-I',str(ROOT/'src/runtime/runtime'),str(ROOT/'tests/runtime/integration/module_retry.c'),
            '-o',str(out/'module_retry.exe')],check=True)
        subprocess.run([str(out/'module_retry.exe')],check=True,timeout=10)
    env = dict(os.environ, NTBOX_NATIVE_DIR=str(ROOT/'artifacts/runtime/native-zig/x64'))
    # The credential integration test exercises the early VERSION.dll entry
    # for both architectures, including a clean checkout without build artifacts.
    from build_proxy import build as build_proxy
    bootstrap = ROOT/'src/runtime/bootstrap'
    for arch in ('x86', 'x64'):
        build_proxy(arch, definition=bootstrap/'version.def', dll_name='VERSION.dll',
                    export_wrapper=bootstrap/'version.c', entry_mode='entry')
    subprocess.run([sys.executable, str(ROOT/'tests/runtime/integration/test_registry_native.py')], env=env, check=True)
    subprocess.run([sys.executable, str(ROOT/'tests/runtime/integration/test_checkpoint.py')], env=env, check=True)
    subprocess.run([sys.executable, str(ROOT/'tests/runtime/integration/test_broker.py')], env=env, check=True)
    subprocess.run([sys.executable, str(ROOT/'tests/runtime/integration/test_launcher.py')], env=env, check=True)
    subprocess.run([sys.executable, str(ROOT/'tests/runtime/integration/test_runtime.py')], env=env, check=True)


if __name__ == '__main__':
    main()
