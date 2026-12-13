"""Build an opt-in proxy experiment; does not deploy or modify an application."""
import argparse
import re
import os
from pathlib import Path
import subprocess

from build_environment import configure_zig_cache

ROOT=Path(__file__).resolve().parents[1]


def build(arch='x86', *, definition=None, dll_name='MSIMG32.dll',dependency_definition=None,dependency_symbol=None,export_wrapper=None,entry_mode='export-proxy',chrome_profile=False,activate_existing=False,local_appdata=False,chromium_profile_dir=None):
    if arch not in ('x86','x64'): raise ValueError('Unsupported architecture')
    if Path(dll_name).name!=dll_name or not dll_name.lower().endswith('.dll'):
        raise ValueError('Expected a DLL filename')
    configure_zig_cache(ROOT)
    if subprocess.check_output(['zig','version'],text=True).strip()!='0.17.0':
        raise ValueError('Zig 0.17.0 required')
    if export_wrapper is not None and not Path(export_wrapper).is_file():raise ValueError('Missing export wrapper')
    if entry_mode not in ('export-proxy','named-export','entry'):raise ValueError('Unsupported entry mode')
    if entry_mode=='named-export' and (arch!='x64' or export_wrapper is None):
        raise ValueError('Named-export requires x64 and an export wrapper')
    if entry_mode=='entry' and export_wrapper is None:
        raise ValueError('Entry mode requires an export wrapper')
    if activate_existing and entry_mode!='entry':
        raise ValueError('Activating an existing instance requires entry mode')
    if local_appdata and (arch!='x64' or entry_mode!='entry' or not activate_existing):
        raise ValueError('Early LOCALAPPDATA requires x64 entry mode with --activate-existing')
    if chromium_profile_dir is not None:
        if not local_appdata or len(chromium_profile_dir)>256 or not re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9 _.-]*(?:/[A-Za-z0-9][A-Za-z0-9 _.-]*)*', chromium_profile_dir):
            raise ValueError('Chromium URL forwarding needs --local-appdata and a relative profile subdirectory')
        if any(part.endswith(('.', ' ')) for part in chromium_profile_dir.split('/')):
            raise ValueError('Invalid Chromium profile subdirectory')
    out=ROOT/('artifacts/runtime/proxy-'+arch)
    if entry_mode=='named-export':out=out/'named-export'
    if entry_mode=='entry':
        out=out/('entry-activate-existing' if activate_existing else 'entry')
        if local_appdata:out=out/'local-appdata'
        if chromium_profile_dir is not None:out=out/'chromium-url'/chromium_profile_dir
    if chrome_profile:
        if arch!='x64' or entry_mode!='export-proxy' or dll_name.lower()!='version.dll' or not export_wrapper:
            raise ValueError('Chrome profile bootstrap requires x64 VERSION.dll export proxy')
        out=out/'chrome-profile'
    out.mkdir(parents=True,exist_ok=True)
    common=['zig','cc','-target',('x86' if arch=='x86' else 'x86_64')+'-windows-gnu','-std=c11','-O1','-Wall','-Wextra','-Werror']
    dependency=[]
    if dependency_definition or dependency_symbol:
        if not dependency_definition or not dependency_symbol or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',dependency_symbol):
            raise ValueError('Dependency definition and C identifier symbol required')
        library=out/'proxy-dependency.lib'
        subprocess.run(['zig','dlltool','-m','i386' if arch=='x86' else 'i386:x86-64','-d',str(dependency_definition),'-l',str(library)],check=True)
        dependency=['-DNTBOX_PROXY_DEPENDENCY_SYMBOL='+dependency_symbol,str(library)]
    export=([('-DNTBOX_PROXY_ENTRY_EXPORT_WRAPPER=1' if entry_mode=='entry' else '-DNTBOX_PROXY_EXPORT_START=1'),str(export_wrapper)] if export_wrapper is not None else [])
    if entry_mode=='named-export':export+=['-DNTBOX_PROXY_NAMED_EXPORT=1',str(ROOT/'src/runtime/bootstrap/export_trigger.c')]
    if chrome_profile:export+=['-DNTBOX_PROXY_CHROME_PROFILE=1']
    if activate_existing:export+=['-DNTBOX_PROXY_ACTIVATE_EXISTING=1']
    if local_appdata:export+=['-DNTBOX_PROXY_LOCAL_APPDATA=1']
    if chromium_profile_dir is not None:
        export += [f'-DNTBOX_PROXY_CHROMIUM_PROFILE_DIR=L"{chromium_profile_dir}"']
    subprocess.run(common+dependency+export+['-shared','-I',str(ROOT/'src/runtime/ipc'),str(ROOT/'src/runtime/bootstrap/proxy.c'),
        str(ROOT/'src/runtime/ipc/client.c'),str(definition or ROOT/'src/runtime/bootstrap/msimg32.def'),'-lbcrypt',*(['-luser32','-lshell32'] if entry_mode=='named-export' or chrome_profile or activate_existing else []),'-o',str(out/dll_name)],check=True)
    subprocess.run(common+['-municode','-I',str(ROOT/'src/runtime/kernel'),str(ROOT/'src/runtime/kernel/registry.c'),
        str(ROOT/'src/runtime/kernel/state.c'),str(ROOT/'src/runtime/broker/broker.c'),'-lntdll','-ladvapi32',
        '-o',str(out/'ntbox_broker.exe')],check=True)
    subprocess.run(common+['-municode',str(ROOT/'tests/runtime/integration/proxy_app.c'),'-ladvapi32','-lmsimg32',
        '-o',str(out/'proxy_app.exe')],check=True)
    system=Path(os.environ['WINDIR'])/('SysWOW64' if arch=='x86' else 'System32')/'msimg32.dll'
    if not system.is_file():raise ValueError('System MSIMG32 is missing')
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch',choices=('x86','x64'),default='x86')
    parser.add_argument('--definition',type=Path)
    parser.add_argument('--dll-name',default='MSIMG32.dll')
    parser.add_argument('--dependency-definition',type=Path)
    parser.add_argument('--dependency-symbol')
    parser.add_argument('--export-wrapper',type=Path,help='Opt-in late bootstrap from an exported function wrapper')
    parser.add_argument('--entry-mode',choices=('export-proxy','named-export','entry'),default='export-proxy')
    parser.add_argument('--chrome-profile',action='store_true')
    parser.add_argument('--activate-existing',action='store_true',help='Activate a running bare-launch instance from the same bundle')
    parser.add_argument('--local-appdata',action='store_true',help='Use bundle storage for LOCALAPPDATA before the application starts')
    parser.add_argument('--chromium-profile-dir',help='Chromium profile subdirectory for URL forwarding')
    args=parser.parse_args()
    print(build(args.arch,definition=args.definition,dll_name=args.dll_name,dependency_definition=args.dependency_definition,dependency_symbol=args.dependency_symbol,export_wrapper=args.export_wrapper,entry_mode=args.entry_mode,chrome_profile=args.chrome_profile,activate_existing=args.activate_existing,local_appdata=args.local_appdata,chromium_profile_dir=args.chromium_profile_dir))
