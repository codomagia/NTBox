import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

from ntbox.bundle import initialize
from tools.package_manual import create

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name=='nt','Windows proxy experiment')
class ProxyTests(unittest.TestCase):
    arch='x86'
    @classmethod
    def setUpClass(cls):
        from scripts.build_proxy import build
        cls.binaries=build(cls.arch)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)
        source=self.base/'Source';(source/'App').mkdir(parents=True)
        shutil.copy2(self.binaries/'proxy_app.exe',source/'App/main.exe')
        config=initialize(source,'App/main.exe','proxy fixture')
        text=config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"')
        text=text.replace('owned_keys = []','owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxProxyFixture"]')
        config.write_text(text,encoding='utf-8')
        (source/'.ntbox/registry/base.reg').write_text('Windows Registry Editor Version 5.00\n\n[HKEY_CURRENT_USER\\Software\\NTBoxProxyFixture]\n"Value"=dword:0000007b\n',encoding='utf-8')
        self.bundle=self.base/'Portable';create(config,self.bundle,arch=self.arch)
        shutil.copy2(self.binaries/'MSIMG32.dll',self.bundle/'App/MSIMG32.dll')
        shutil.copy2(Path(os.environ['WINDIR'])/('SysWOW64' if self.arch=='x86' else 'System32')/'msimg32.dll',self.bundle/'App/ntbox_msimg32_system.dll')
        shutil.copy2(self.binaries/'ntbox_broker.exe',self.bundle/'.ntbox/runtime/ntbox_broker.exe')
        # Remove the external launcher: this test must have no route through Start.
        (self.bundle/'Start.exe').unlink()
        self.addCleanup(self.wait_broker)

    def host_absent(self):
        import winreg
        with self.assertRaises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\NTBoxProxyFixture',0,winreg.KEY_READ|(winreg.KEY_WOW64_32KEY if self.arch=='x86' else winreg.KEY_WOW64_64KEY))

    def run_app(self,*args):
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('NTBOX_')}
        return subprocess.run([str(self.bundle/'App/main.exe'),*args],cwd=self.base,env=env,
            capture_output=True,text=True,timeout=30,creationflags=0x08000000)

    def wait_broker(self):
        import ctypes as c
        import ctypes.wintypes as w
        api=c.WinDLL('kernel32',use_last_error=True)
        api.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];api.OpenProcess.restype=w.HANDLE
        api.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];api.CloseHandle.argtypes=[w.HANDLE]
        records=list((self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json'))
        for path in records:
            record=json.loads(path.read_bytes())
            if record['broker_pid']:
                handle=api.OpenProcess(0x100000,False,record['broker_pid'])
                if handle:
                    try:self.assertEqual(api.WaitForSingleObject(handle,10000),0)
                    finally:api.CloseHandle(handle)

    def test_direct_exe_virtualizes_before_entry_and_persists_without_launcher(self):
        self.host_absent();exe=self.bundle/'App/main.exe';before=hashlib.sha256(exe.read_bytes()).hexdigest()
        first=self.run_app();self.assertEqual(first.returncode,0,first.stdout+first.stderr)
        self.wait_broker();self.assertTrue((self.bundle/'.ntbox/state/registry-test.bin').exists())
        second=self.run_app('--reopen');self.assertEqual(second.returncode,0,second.stdout+second.stderr)
        self.wait_broker();self.host_absent()
        self.assertEqual(hashlib.sha256(exe.read_bytes()).hexdigest(),before)
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),2);self.assertTrue(all(r['status']==0 and r['stage']==4 for r in records))

    def test_stale_config_fails_closed_before_original_entry(self):
        with (self.bundle/'ntbox.toml').open('a',encoding='utf-8') as stream:stream.write('\n# changed\n')
        run=self.run_app();self.assertEqual(run.returncode,66,run.stdout+run.stderr)
        self.host_absent();self.wait_broker()

    def test_extended_same_exe_child_joins_existing_broker_at_entry(self):
        run=self.run_app('--spawn');self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.wait_broker();self.host_absent()
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),2)
        self.assertTrue(all(r['status']==0 and r['stage']==4 for r in records))
        self.assertEqual(sum(bool(r['broker_pid']) for r in records),1)

    def test_restricted_token_child_with_custom_environment_joins_existing_broker(self):
        run=self.run_app('--spawn-as-user');self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.wait_broker();self.host_absent()
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),2)
        self.assertTrue(all(r['status']==0 and r['stage']==4 for r in records))
        self.assertEqual(sum(bool(r['broker_pid']) for r in records),1)

    def test_low_integrity_child_can_use_session_without_host_registry_write(self):
        run=self.run_app('--spawn-low');self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.wait_broker();self.host_absent()
        # Low-integrity children cannot write the medium-integrity reports dir.
        # Their exit0 verifies registry read/COW/forwarding, not a missing report.
        reopen=self.run_app('--reopen');self.assertEqual(reopen.returncode,0,reopen.stdout+reopen.stderr)
        self.wait_broker()

    def test_missing_runtime_fails_closed_and_owner_broker_exits(self):
        (self.bundle/'.ntbox/runtime/ntbox_runtime.dll').unlink()
        run=self.run_app();self.assertEqual(run.returncode,126,run.stdout+run.stderr)
        self.wait_broker();self.host_absent()
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),1);self.assertEqual(records[0]['status'],126)

    def test_missing_broker_preserves_error_and_never_enters_application(self):
        (self.bundle/'.ntbox/runtime/ntbox_broker.exe').unlink()
        run=self.run_app();self.assertEqual(run.returncode,2,run.stdout+run.stderr)
        self.host_absent()
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),1);self.assertEqual(records[0]['status'],2)


class ProxyX64Tests(ProxyTests):
    arch='x64'


class ProxyStaticDependencyTests(ProxyX64Tests):
    @classmethod
    def setUpClass(cls):
        from scripts.build_proxy import build
        with tempfile.TemporaryDirectory() as tmp:
            definition=Path(tmp)/'genuine.def'
            definition.write_text('LIBRARY ntbox_msimg32_system.dll\nEXPORTS\nTransparentBlt @5\n',encoding='ascii')
            cls.binaries=build('x64',dependency_definition=definition,dependency_symbol='TransparentBlt')


@unittest.skipUnless(os.name=='nt','Windows export bootstrap')
class ExportProxyTests(unittest.TestCase):
    arch='x64'
    run_app=ProxyTests.run_app
    wait_broker=ProxyTests.wait_broker
    host_absent=ProxyTests.host_absent
    @classmethod
    def setUpClass(cls):
        from scripts.build_proxy import build
        cls.binaries=build('x64',definition=ROOT/'src/runtime/bootstrap/dwrite.def',dll_name='DWRITE.dll',export_wrapper=ROOT/'src/runtime/bootstrap/dwrite.c')
        subprocess.run(['zig','cc','-target','x86_64-windows-gnu','-std=c11','-O1','-Wall','-Wextra','-Werror','-municode',str(ROOT/'tests/runtime/integration/export_proxy_app.c'),'-ldwrite','-ladvapi32','-o',str(cls.binaries/'export_proxy_app.exe')],check=True)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)
        source=self.base/'Source';(source/'App').mkdir(parents=True)
        shutil.copy2(self.binaries/'export_proxy_app.exe',source/'App/main.exe')
        shutil.copy2(self.binaries/'DWRITE.dll',source/'App/DWRITE.dll')
        config=initialize(source,'App/main.exe','export proxy fixture')
        text=config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"').replace('owned_keys = []','owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxProxyFixture"]')
        text=text.replace('children = "inherit"','children = "inherit"\nbootstrap = "export-proxy"\nbootstrap_dll = "App/DWRITE.dll"')
        text+='\n[processes]\nrestricted_token = "host"\nprefer_system32 = true\n'
        config.write_text(text,encoding='utf-8');self.bundle=self.base/'Portable';create(config,self.bundle,arch='x64')
        self.assertFalse((self.bundle/'Start.exe').exists());self.addCleanup(self.wait_broker)
    def test_export_bootstrap_profile_policy_child_and_reopen_without_launcher(self):
        self.host_absent();before=hashlib.sha256((self.bundle/'App/main.exe').read_bytes()).hexdigest()
        for arguments in ((),('--reopen',)):
            result=self.run_app(*arguments);self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.wait_broker();self.host_absent()
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),2)
        self.assertTrue(all(r['mode']=='proxy-export' and r['stage']==4 and r['status']==0 for r in records))
        self.assertEqual(hashlib.sha256((self.bundle/'App/main.exe').read_bytes()).hexdigest(),before)
    def test_export_bootstrap_rejects_missing_required_policy_before_registry_write(self):
        (self.bundle/'.ntbox/processes.bin').unlink()
        result=self.run_app();self.assertNotEqual(result.returncode,0);self.wait_broker();self.host_absent()


@unittest.skipUnless(os.name=='nt','Windows named export bootstrap')
class NamedExportTests(unittest.TestCase):
    run_app=ProxyTests.run_app
    wait_broker=ProxyTests.wait_broker
    @classmethod
    def setUpClass(cls):
        from scripts.build_proxy import build
        cls.binaries=build('x64',definition=ROOT/'src/runtime/bootstrap/dwrite.def',dll_name='DWRITE.dll',export_wrapper=ROOT/'src/runtime/bootstrap/dwrite.c',entry_mode='named-export')
        common=['zig','cc','-target','x86_64-windows-gnu','-std=c11','-O1','-Wall','-Wextra','-Werror']
        definition=cls.binaries/'fixture-dwrite.def';definition.write_text('LIBRARY DWRITE.dll\nEXPORTS\nDWriteCreateFactory\n',encoding='utf-8')
        library=cls.binaries/'fixture-dwrite.lib'
        subprocess.run(['zig','dlltool','-m','i386:x86-64','-d',str(definition),'-l',str(library)],check=True)
        subprocess.run(common+['-shared',str(ROOT/'tests/runtime/integration/named_export_parent.c'),str(library),'-ladvapi32','-o',str(cls.binaries/'trigger_parent.dll')],check=True)
        subprocess.run(common+[str(ROOT/'tests/runtime/integration/named_export_app.c'),'-o',str(cls.binaries/'named_export_app.exe')],check=True)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)
        source=self.base/'Source';(source/'App').mkdir(parents=True)
        for name in ['trigger_parent.dll','DWRITE.dll']:shutil.copy2(self.binaries/name,source/'App'/name)
        shutil.copy2(self.binaries/'named_export_app.exe',source/'App/main.exe')
        config=initialize(source,'App/main.exe','named export fixture')
        text=config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"').replace('owned_keys = []','owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxExportTriggerFixture"]')
        text=text.replace('children = "inherit"','children = "inherit"\nbootstrap = "named-export"\nbootstrap_dll = "App/DWRITE.dll"\nbootstrap_module = "App/trigger_parent.dll"\nbootstrap_export = "FixtureMain"')
        config.write_text(text,encoding='utf-8')
        (source/'.ntbox/registry/base.reg').write_text('Windows Registry Editor Version 5.00\n\n[HKEY_CURRENT_USER\\Software\\NTBoxExportTriggerFixture]\n"Value"=dword:0000007b\n',encoding='utf-8')
        self.bundle=self.base/'Portable';create(config,self.bundle,arch='x64');self.assertFalse((self.bundle/'Start.exe').exists());self.addCleanup(self.wait_broker)
    def host_absent(self):
        import winreg
        with self.assertRaises(FileNotFoundError):winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\NTBoxExportTriggerFixture')
    def test_named_export_parameters_cow_restart_and_relocation(self):
        self.host_absent();before=hashlib.sha256((self.bundle/'App/main.exe').read_bytes()).hexdigest()
        for index in range(2):
            result=self.run_app();self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.wait_broker();self.host_absent()
            if index==0:
                moved=self.base/'Moved portable';self.bundle.rename(moved);self.bundle=moved
        records=[json.loads(p.read_bytes()) for p in (self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')]
        self.assertEqual(len(records),2);self.assertTrue(all(r['mode']=='proxy-named-export' and r['status']==0 and r['stage']==4 for r in records))
        self.assertEqual(hashlib.sha256((self.bundle/'App/main.exe').read_bytes()).hexdigest(),before)
    def test_required_entry_plan_missing_corrupt_stale_or_invalid_target_fails_before_target(self):
        import struct
        path=self.bundle/'.ntbox/bootstrap.bin';original=path.read_bytes()
        variants=[None,b'',b'XXXX'+original[4:],original[:4]+struct.pack('<I',2)+original[8:],original[:8]+b'x'*32+original[40:],original[:2088]+b'MissingExport'+b'\0'*(128-13),original[:40]+('../escape.dll'.encode('utf-16-le')+b'\0'*(2048-len('../escape.dll'.encode('utf-16-le'))))+original[2088:]]
        for value in variants:
            with self.subTest(value=None if value is None else len(value)):
                if value is None:path.unlink(missing_ok=True)
                else:path.write_bytes(value)
                result=self.run_app('--expect-missing');self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertFalse(list((self.bundle/'.ntbox/reports').glob('proxy-bootstrap-*.json')));self.host_absent()
        path.write_bytes(original)
    def test_changed_config_aborts_before_target(self):
        with (self.bundle/'ntbox.toml').open('a',encoding='utf-8') as file:file.write('\n# stale config\n')
        result=self.run_app();self.assertEqual(result.returncode,66,result.stdout+result.stderr);self.host_absent()
