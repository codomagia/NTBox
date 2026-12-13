import csv
import json
import os
from unittest.mock import patch
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import winreg
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'src/management'))
from ntbox.bundle import initialize
from tools.package_lifecycle import package


class RuntimeTests(unittest.TestCase):

    def test_state_access_after_copy_in_start_and_direct(self):
        sid = next(csv.reader([subprocess.check_output(
            ['whoami', '/user', '/fo', 'csv', '/nh'], text=True).strip()]))[1]
        fixture = ROOT / 'artifacts/runtime/native-zig/x64/state_access_app.exe'
        for direct in (False, True):
            with self.subTest(direct=direct):
                root = self.base / f'state-access-{direct}'
                (root / 'App').mkdir(parents=True)
                shutil.copy2(fixture, root / 'App/test.exe')
                config = initialize(root, 'App/test.exe', 'state-access-test')
                text = config.read_text(encoding='utf-8')
                text = text.replace('owned_keys = []', 'owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxFixture"]')
                if direct:
                    shutil.copy2(ROOT / 'artifacts/runtime/proxy-x64/entry/VERSION.dll', root / 'App/VERSION.dll')
                    text = text.replace('[storage]', 'bootstrap = "export-proxy"\nbootstrap_dll = "App/VERSION.dll"\n\n[storage]')
                config.write_text(text + '\n[state_access]\nfull_control = ["roaming/owned"]\n', encoding='utf-8')
                state = root / '.ntbox/state/roaming'
                (state / 'owned/child').mkdir(parents=True)
                (state / 'other').mkdir()
                package(config, 'x64')
                copied = self.base / f'state-access-copy-{direct}'
                shutil.copytree(root, copied)
                state = copied / '.ntbox/state/roaming'

                # Only this test tree gets a DACL. The owner can still open WRITE_DAC.
                for folder in (state / 'owned', state / 'other'):
                    subprocess.run(['icacls', str(folder), '/grant:r', f'*{sid}:(OI)(CI)M',
                                    '/inheritance:r'], check=True, capture_output=True)
                subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J',
                                str(state / 'owned/link'), str(state / 'other')],
                               check=True, capture_output=True)
                for folder in (state / 'owned/child', state / 'other'):
                    probe = subprocess.run([str(fixture), str(folder)], capture_output=True, timeout=10)
                    self.assertEqual(probe.returncode, 5, probe.stderr)
                command = [str(copied / 'App/test.exe')] if direct else [str(copied / 'Start.exe'), '--']
                run = subprocess.run(command, cwd=self.base, capture_output=True, timeout=30,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(run.returncode, 0, run.stderr)

    def test_generic_credential_is_scoped_to_portable_state(self):
        for arch in ('x86', 'x64'):
            with self.subTest(arch=arch):
                target = 'NTBoxTest:' + uuid.uuid4().hex
                fixture = ROOT / f'artifacts/runtime/native-zig/{arch}/credential_app.exe'
                self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 10)
                roots = []
                for number in range(2):
                    root = self.base / f'{arch}-credentials-{number}'
                    (root / 'App').mkdir(parents=True)
                    shutil.copy2(fixture, root / 'App/test.exe')
                    config = initialize(root, 'App/test.exe', 'credentials-test')
                    text = config.read_text(encoding='utf-8')
                    text = text.replace('owned_keys = []', 'owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxFixture"]')
                    text += '\n[credentials]\ntargets = ' + json.dumps([target]) + '\n'
                    config.write_text(text, encoding='utf-8')
                    package(config, arch)
                    roots.append(root)

                def invoke(root, operation):
                    return subprocess.run([str(root / 'Start.exe'), '--', target, operation],
                                          cwd=self.base, capture_output=True, timeout=30,
                                          creationflags=subprocess.CREATE_NO_WINDOW).returncode

                self.assertEqual(invoke(roots[0], 'write-child'), 0)
                self.assertEqual(invoke(roots[0], 'enumerate'), 0)
                self.assertEqual(invoke(roots[0], 'enumerate-filtered'), 0)
                self.assertEqual(invoke(roots[0], 'unsupported'), 0)
                self.assertEqual(invoke(roots[0], 'read'), 0)
                self.assertEqual(invoke(roots[1], 'read'), 10)
                self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 10)
                from ntbox.state_rebase import rebase
                rebased, _ = rebase((roots[0] / '.ntbox/base.bin').read_bytes(),
                                    (roots[0] / '.ntbox/state/registry-test.bin').read_bytes(),
                                    (roots[1] / '.ntbox/base.bin').read_bytes())
                (roots[1] / '.ntbox/state/registry-test.bin').write_bytes(rebased)
                self.assertEqual(invoke(roots[1], 'read'), 0)
                self.assertEqual(invoke(roots[1], 'delete'), 0)
                self.assertEqual(invoke(roots[0], 'read'), 0)
                moved = self.base / f'{arch}-credentials-moved'
                shutil.copytree(roots[0], moved)
                self.assertEqual(invoke(moved, 'read'), 0)
                self.assertEqual(invoke(moved, 'delete'), 0)
                self.assertEqual(invoke(moved, 'read'), 10)
                self.assertEqual(invoke(roots[0], 'read'), 0)

                direct = self.base / f'{arch}-credentials-direct'
                (direct / 'App').mkdir(parents=True)
                shutil.copy2(fixture, direct / 'App/test.exe')
                shutil.copy2(ROOT / f'artifacts/runtime/proxy-{arch}/entry/VERSION.dll',
                             direct / 'App/VERSION.dll')
                config = initialize(direct, 'App/test.exe', 'credentials-direct-test')
                text = config.read_text(encoding='utf-8')
                text = text.replace('owned_keys = []', 'owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxFixture"]')
                text = text.replace('[storage]', 'bootstrap = "export-proxy"\nbootstrap_dll = "App/VERSION.dll"\n\n[storage]')
                text += '\n[credentials]\ntargets = ' + json.dumps([target]) + '\n'
                config.write_text(text, encoding='utf-8')
                package(config, arch)

                def invoke_direct(operation):
                    return subprocess.run([str(direct / 'App/test.exe'), target, operation],
                                          cwd=self.base, capture_output=True, timeout=30,
                                          creationflags=subprocess.CREATE_NO_WINDOW).returncode

                self.assertEqual(invoke_direct('read'), 10)
                self.assertEqual(invoke_direct('write-child'), 0)
                self.assertEqual(invoke_direct('enumerate'), 0)
                self.assertEqual(invoke_direct('enumerate-filtered'), 0)
                self.assertEqual(invoke_direct('unsupported'), 0)
                self.assertEqual(invoke_direct('read'), 0)
                direct_copy = self.base / f'{arch}-credentials-direct-copy'
                shutil.copytree(direct, direct_copy)
                copied = subprocess.run([str(direct_copy / 'App/test.exe'), target, 'read'],
                                        cwd=self.base, capture_output=True, timeout=30,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(copied.returncode, 0)
                self.assertEqual(invoke_direct('delete'), 0)
                self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 10)

                for root, run in ((roots[1], lambda: invoke(roots[1], 'write')),
                                  (direct, lambda: invoke_direct('write'))):
                    plan = root / '.ntbox/credentials.bin'
                    original = plan.read_bytes()
                    plan.write_bytes(original[:4] + b'\x00\x00\x00\x00' + original[8:])
                    self.assertNotEqual(run(), 0)
                    plan.unlink()
                    self.assertNotEqual(run(), 0)
                    self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 10)

    def test_selected_credential_does_not_modify_existing_host_value(self):
        target = 'NTBoxTest:' + uuid.uuid4().hex
        other = 'NTBoxTest:' + uuid.uuid4().hex
        fixture = ROOT / 'artifacts/runtime/native-zig/x64/credential_app.exe'
        self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 10)
        self.assertEqual(subprocess.run([str(fixture), other, 'read']).returncode, 10)
        try:
            self.assertEqual(subprocess.run([str(fixture), target, 'write']).returncode, 0)
            self.assertEqual(subprocess.run([str(fixture), other, 'write-attribute']).returncode, 0)
            root = self.base / 'credential-host-protection'
            (root / 'App').mkdir(parents=True)
            shutil.copy2(fixture, root / 'App/test.exe')
            config = initialize(root, 'App/test.exe', 'credentials-test')
            text = config.read_text(encoding='utf-8')
            text = text.replace('owned_keys = []', 'owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\NTBoxFixture"]')
            text += '\n[credentials]\ntargets = ' + json.dumps([target]) + '\n'
            config.write_text(text, encoding='utf-8')
            package(config, 'x64')

            def invoke(operation):
                return subprocess.run([str(root / 'Start.exe'), '--', target, operation],
                                      cwd=self.base, capture_output=True, timeout=30,
                                      creationflags=subprocess.CREATE_NO_WINDOW).returncode

            self.assertEqual(invoke('read'), 10)
            self.assertEqual(invoke('enumerate-missing'), 0)
            self.assertEqual(invoke('write'), 0)
            self.assertEqual(invoke('enumerate'), 0)
            visible = subprocess.run([str(root / 'Start.exe'), '--', other, 'enumerate-attribute'],
                                     cwd=self.base, capture_output=True, timeout=30,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(visible.returncode, 0)
            self.assertEqual(invoke('delete'), 0)
            self.assertEqual(subprocess.run([str(fixture), target, 'read']).returncode, 0)
        finally:
            subprocess.run([str(fixture), target, 'delete'], check=False)
            subprocess.run([str(fixture), other, 'delete'], check=False)

    def test_zero_extended_predefined_roots_match_canonical_without_host_writes(self):
        for arch in ('x64','x86'):
            with self.subTest(arch=arch):
                with patch(__name__+'.package'):
                    root,key=self.bundle(arch,program='predefined_registry_app',diagnostics={
                        'file_trace':'off','file_trace_max_bytes':1048576,
                        'registry_trace':'all','registry_trace_max_bytes':1048576})
                hives=['HKEY_CURRENT_USER','HKEY_LOCAL_MACHINE','HKEY_CLASSES_ROOT']
                config=root/'ntbox.toml';text=config.read_text()
                text=text.replace('owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+key]),
                                  'owned_keys = '+json.dumps([h+'\\'+key for h in hives]))
                config.write_text(text)
                (root/'.ntbox/registry/base.reg').write_text('Windows Registry Editor Version 5.00\n'+
                    ''.join('\n['+h+'\\'+key+']\n"seed"=dword:0000002a\n' for h in hives),encoding='utf-8')
                package(config,arch)
                result=self.run_start(root)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn(b'PREDEFINED ALIASES PASS',result.stdout)
                events=[json.loads(line) for path in (root/'.ntbox/logs').glob('registry-*.jsonl')
                        for line in path.read_text(encoding='utf-8').splitlines()]
                for hive in hives:
                    self.assertTrue(any(e.get('api')=='RegGetValueW' and e.get('value')=='seed' and
                        e.get('route')=='virtual' and e.get('key')==hive+'\\'+key for e in events))
                for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CLASSES_ROOT):
                    for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                        with self.assertRaises(FileNotFoundError):winreg.OpenKey(hive,key,0,winreg.KEY_READ|view)

    def test_reopen_during_visible_window_shutdown_is_not_lost(self):
        import time
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,program='relaunch_app',extra_arguments=('--closing-window',))
                processes=[]
                def wait_file(name):
                    deadline=time.monotonic()+8
                    while not (root/'App'/name).exists():
                        self.assertLess(time.monotonic(),deadline,name)
                        time.sleep(.01)
                try:
                    processes.append(subprocess.Popen([str(root/'Start.exe')],cwd=self.base,
                        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW))
                    wait_file('window-run1.txt');(root/'App/begin-close.txt').write_text('close')
                    wait_file('closing-window.txt')
                    processes.append(subprocess.Popen([str(root/'Start.exe')],cwd=self.base,
                        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW))
                    wait_file('window-run2.txt')
                    self.assertNotEqual((root/'App/window-run1.txt').read_text(),(root/'App/window-run2.txt').read_text())
                    self.assertIsNone(processes[1].poll())
                    (root/'App/finish-window.txt').write_text('done')
                    for p in processes:
                        output,_=p.communicate(timeout=8)
                        self.assertEqual(p.returncode,0,output)
                    self.absent_on_host(key)
                finally:
                    (root/'App/finish-window.txt').write_text('done')
                    for p in processes:
                        if p.poll() is None:p.kill()
                        p.communicate(timeout=5)

    def test_default_launch_and_forwarded_arguments_share_live_registry(self):
        import time
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,program='relaunch_app')
                owner=subprocess.Popen([str(root/'Start.exe')],cwd=self.base,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    deadline=time.monotonic()+10
                    while not (root/'App/owner-ready.txt').exists():
                        self.assertIsNone(owner.poll());self.assertLess(time.monotonic(),deadline);time.sleep(.02)
                    expected=['https://example.invalid/a?x=1&y=2','space value','quote"inside','tail\\','', '--new-window']
                    relative='файл с пробелом & test.html';(self.base/relative).write_text('<title>test</title>')
                    result=subprocess.run([str(root/'Start.exe'),'--',*expected,relative],cwd=self.base,capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(result.returncode,0,result.stderr)
                    expected.append(str(self.base/relative))
                    deadline=time.monotonic()+8
                    while not (root/'App/forwarded.txt').exists():
                        self.assertLess(time.monotonic(),deadline);time.sleep(.02)
                    self.assertEqual((root/'App/forwarded.txt').read_text(encoding='utf-8-sig').splitlines(),['arg='+x for x in expected])
                    (root/'App/stop-owner.txt').write_text('stop')
                    stdout,stderr=owner.communicate(timeout=8);self.assertEqual(owner.returncode,0,stderr)
                    self.absent_on_host(key)
                finally:
                    if owner.poll() is None:owner.kill()
                    owner.communicate(timeout=5)
                cold,cold_key=self.bundle(arch,program='relaunch_app',directory=arch+'-cold')
                result=subprocess.run([str(cold/'Start.exe'),'--','--cold',*expected],cwd=self.base,capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual((cold/'App/forwarded.txt').read_text(encoding='utf-8-sig').splitlines(),['arg='+x for x in expected])
                self.absent_on_host(cold_key)

    def test_taskbar_identity_relaunch_and_application_override(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,program='shell_app')
                result=subprocess.run([str(root/'Start.exe'),'--taskbar'],cwd=self.base,capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn(b'SHELL PASS',result.stdout)
                lines=(root/'App/shell-observed.txt').read_text(encoding='utf-8-sig').splitlines()
                self.assertIn('property2="'+str(root/'Start.exe')+'"',lines)
                identity=next(s for s in lines if s.startswith('property5=NTBox.Portable.'))
                self.assertIn('run=1',lines)
                result=subprocess.run([str(root/'Start.exe')],cwd=self.base,capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode,0,result.stderr)
                again=(root/'App/shell-observed.txt').read_text(encoding='utf-8-sig').splitlines()
                self.assertIn('property2="'+str(root/'Start.exe')+'"',again)
                self.assertIn(identity,again);self.assertIn('run=2',again)
                self.absent_on_host(key)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
    def bundle(self,arch,program='registry_app',profile=False,file_source=None,directory=None,diagnostics=None,logs=None,com=False,extra_arguments=(),file_environment=False,extra_owned=(),metadata=False,physical_metadata=False,processes=None,children="inherit"):
        root=self.base/(directory or arch); (root/'App').mkdir(parents=True)
        shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/{program}.exe',root/'App/test.exe')
        if program=='modules_app':
            for name in ('startup_plugin','late_plugin','fake_provider'):
                shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/{name}.dll',root/f'App/{name}.dll')
        subkey='Software\\NTBoxFixture_'+uuid.uuid4().hex
        config=initialize(root,'App/test.exe','registry-fixture')
        text=config.read_text(encoding='utf-8').replace('arguments = []','arguments = '+json.dumps([subkey,*extra_arguments]))
        text=text.replace('owned_keys = []','owned_keys = '+json.dumps([*extra_owned,'HKEY_CURRENT_USER\\'+subkey]))
        text=text.replace('children = "inherit"','children = '+json.dumps(children))
        if processes is not None:text+='\n[processes]\n'+''.join(k+' = '+json.dumps(v)+'\n' for k,v in processes.items())
        if metadata:text=text.replace('[registry]','[registry]\ncom_metadata = true')
        if logs: text=text.replace('logs = ".ntbox/logs"','logs = '+json.dumps(logs))
        if file_source:
            text=text.replace('arguments = '+json.dumps([subkey]),'arguments = '+json.dumps([str(file_source)]))
            for source,target in ((file_source,'.ntbox/state/files'),(file_source/'nested','.ntbox/state/specific')):
                source_text=str(source)
                if file_environment:source_text='%NTBOX_FIXTURE_PARENT%\\'+source.relative_to(file_source.parent).as_posix().replace('/','\\')
                text+='\n[[redirects]]\nsource = '+json.dumps(source_text)+'\ntarget = '+json.dumps(target)+'\n'
        if diagnostics:
            text+='\n[diagnostics]\n'+''.join(k+' = '+json.dumps(v)+'\n' for k,v in diagnostics.items())
        if com:
            server=root/'App/COM сервер/com_server.dll'; server.parent.mkdir()
            shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/com_server.dll',server)
            shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/com_dependency.dll',server.parent/'com_dependency.dll')
            if com=='registry':
                text+='\n[com]\nregistry_discovery = true\n'
                reg='Windows Registry Editor Version 5.00\n'
                # Real fixture class is last; exercise lookup and initialization beyond 128.
                clsids=[str(uuid.UUID(int=i)) for i in range(1,161)]
                clsids.append('B1B2586D-9D61-49CD-8E22-6EF8D055A409')
                for guid in clsids:
                    reg+='\n[HKEY_CLASSES_ROOT\\CLSID\\{'+guid+'}\\InprocServer32]\n'
                    reg+='@='+json.dumps('C:\\NTBoxCom\\com_server.dll')+'\n"ThreadingModel"="Both"\n'
                (root/'.ntbox/registry/base.reg').write_text(reg,encoding='utf-8')
                (root/'.ntbox/registry/paths.json').write_text(json.dumps(dict(version=1,
                    prefixes=[dict(source='C:\\NTBoxCom',target='App/COM сервер')],system_components={},state_values=[],clear_history_keys=[])),encoding='utf-8')
            else:
                text+='\n[[com.classes]]\nclsid = "{B1B2586D-9D61-49CD-8E22-6EF8D055A409}"\n'
                text+='server = "App/COM сервер/com_server.dll"\nthreading_model = "Both"\n'
        if program=='provider_registry_app' and '--matrix' not in extra_arguments:
            lib='HKEY_CLASSES_ROOT\\TypeLib\\{D43ABC28-9D8D-441D-A9A0-C239C79C0F33}'
            if not metadata:
                text=text.replace('owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+subkey]),
                                  'owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+subkey,lib]))
            subprocess.run([str(root/'App/test.exe'),'--generate',str(root/'App/types.tlb')],check=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
            reg='Windows Registry Editor Version 5.00\n\n'
            for leaf in ('win32','win64'):
                reg+='['+lib+'\\1.0\\0\\'+leaf+']\n@='+json.dumps('C:\\NTBoxFixture\\types.tlb')+'\n\n'
            (root/'.ntbox/registry/base.reg').write_text(reg,encoding='utf-8')
            (root/'.ntbox/registry/paths.json').write_text(json.dumps(dict(version=1,
                prefixes=[dict(source='C:\\NTBoxFixture',target='App')],system_components={},state_values=[],clear_history_keys=[])),encoding='utf-8')
        config.write_text(text,encoding='utf-8')
        if profile:
            quote=lambda value:json.dumps(value,ensure_ascii=False)
            full='HKEY_CURRENT_USER\\'+subkey
            reg='Windows Registry Editor Version 5.00\n\n['+full+']\n'
            for name,value in {'InstallPath':'C:\\Legacy\\App','Tool':'"C:\\Legacy\\App\\tool.dll", 103',
                               'UserDir':'D:\\OriginalDocs\\','WritablePath':'C:\\Legacy\\App','Deleted':'base-value'}.items():
                reg+=quote(name)+'='+quote(value)+'\n'
            reg+='"Setting"=dword:00000007\n\n['+full+'\\SeedChild]\n"x"="base"\n'
            reg+='\n[HKEY_CURRENT_USER\\Software\\UnownedFixture]\n"x"="excluded"\n'
            (root/'.ntbox/registry/base.reg').write_text(reg,encoding='utf-8')
            (root/'App/tool.dll').write_bytes(b'path target, never executed')
            policy={'version':1,'prefixes':[{'source':'C:\\Legacy\\App','target':'App'}],
                    'system_components':{},'state_values':[{'key':full,'name':'UserDir','target':'.ntbox/state/docs'}],
                    'clear_history_keys':[]}
            (root/'.ntbox/registry/paths.json').write_text(json.dumps(policy),encoding='utf-8')
        if physical_metadata:
            snapshot=root/'.ntbox/registry/base.reg'
            snapshot.write_text(snapshot.read_text(encoding='utf-8').replace('HKEY_CLASSES_ROOT\\','HKEY_LOCAL_MACHINE\\Software\\Classes\\'),encoding='utf-8')
        package(config,arch)
        return root,subkey
    def run_start(self,root):
        return subprocess.run([str(root/'Start.exe'),'--registry-test'],cwd=self.base,timeout=20,
            capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    def test_profile_process_policy_matches_actual_children_and_source_mutations(self):
        for arch in ('x86','x64'):
            for name,settings,children in [('default',None,'inherit'),('native',{'restricted_token':'host'},'inherit'),('system32',{'restricted_token':'host','prefer_system32':True},'inherit'),('none',None,'none')]:
                with self.subTest(arch=arch,policy=name):
                    host=children=='none' or (settings or {}).get('restricted_token')=='host'
                    prefer=(settings or {}).get('prefer_system32',False)
                    root,key=self.bundle(arch,'process_policy_app',directory=arch+'-'+name,processes=settings,children=children,extra_arguments=[str(int(host)),str(int(prefer)),str(int(children=='none'))])
                    result=self.run_start(root)
                    self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                    self.assertIn(b'PROCESS POLICY PASS',result.stdout)
                    self.absent_on_host(key)

    def test_explicit_process_policy_fails_closed_on_missing_corrupt_or_stale_plan(self):
        import struct
        for arch in ('x86','x64'):
            for problem in ('missing','truncated','flags','stale'):
                root,key=self.bundle(arch,directory=arch+'-'+problem,processes={'restricted_token':'host'})
                plan=root/'.ntbox/processes.bin';raw=bytearray(plan.read_bytes())
                self.assertEqual(struct.unpack_from('<I',(root/'.ntbox/launch.bin').read_bytes(),4)[0],3)
                if problem=='missing':plan.unlink()
                else:
                    if problem=='truncated':raw=raw[:8]
                    elif problem=='flags':struct.pack_into('<I',raw,8,0x80)
                    else:raw[12]^=1
                    plan.write_bytes(raw)
                result=self.run_start(root)
                self.assertEqual(result.returncode,71,result.stdout+result.stderr)
                self.absent_on_host(key)

    def test_default_policy_is_required_and_old_launch_revision_is_rejected(self):
        import struct
        for arch in ('x86','x64'):
            root,key=self.bundle(arch,directory=arch+'-current-default')
            plan=root/'.ntbox/launch.bin';raw=bytearray(plan.read_bytes())
            self.assertEqual(struct.unpack_from('<I',raw,4)[0],3)
            (root/'.ntbox/processes.bin').unlink()
            self.assertEqual(self.run_start(root).returncode,71)
            struct.pack_into('<I',raw,4,1);plan.write_bytes(raw)
            self.assertEqual(self.run_start(root).returncode,65)
            self.absent_on_host(key)

    def test_many_owned_roots_do_not_require_claiming_a_shared_parent(self):
        for arch in ('x86','x64'):
            root,key=self.bundle(arch,extra_owned=['HKEY_CURRENT_USER\\Software\\Unused_'+str(i) for i in range(8200)])
            result=self.run_start(root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.absent_on_host(key)
    def test_environment_redirects_expand_at_launch_and_missing_variable_aborts(self):
        for arch in ('x86','x64'):
            source=self.base/('Environment source '+arch)
            sibling=Path(str(source)+'Extra');sibling.mkdir();(sibling/'boundary.txt').write_bytes(b'unowned fixture')
            root,key=self.bundle(arch,'files_app',file_source=source,file_environment=True)
            (root/'.ntbox/state/specific').mkdir(parents=True,exist_ok=True)
            with patch.dict(os.environ,{'NTBOX_FIXTURE_PARENT':str(source.parent)}):
                result=self.run_start(root)
                self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse(source.exists());self.absent_on_host(key)
            env=dict(os.environ);env.pop('NTBOX_FIXTURE_PARENT',None)
            result=subprocess.run([str(root/'Start.exe'),'--registry-test'],env=env,capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode,71,result.stderr)
    def test_automatic_metadata_ownership_serves_real_windows_typelib_reader(self):
        for arch in ('x86','x64'):
            root,key=self.bundle(arch,'provider_registry_app',metadata=True)
            result=self.run_start(root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn(b'PROVIDER PASS',result.stdout)
            self.absent_on_host(key)

    def test_physical_metadata_serves_hkcr_without_synthesized_registry_data(self):
        for arch in ('x86','x64'):
            root,key=self.bundle(arch,'provider_registry_app',metadata=True,physical_metadata=True)
            self.assertNotIn('HKEY_CLASSES_ROOT', (root/'.ntbox/registry/base.reg').read_text(encoding='utf-8'))
            result=self.run_start(root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn(b'PROVIDER PASS',result.stdout)
            self.absent_on_host(key)
    def test_kernelbase_exports_and_system_typelib_reader_use_virtual_registry(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'provider_registry_app',diagnostics={'registry_trace':'all'})
                moved=self.base/('Поставщики '+arch);root.rename(moved)
                self.absent_on_host(key)
                for _ in range(2):
                    result=self.run_start(moved)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertIn(b'PROVIDER PASS',result.stdout)
                events=[json.loads(line) for path in (moved/'.ntbox/logs').glob('registry-*') for line in path.read_text(encoding='utf-8').splitlines()]
                self.assertTrue(any(e.get('api')=='RegGetValueW' and e.get('route')=='virtual' and e['result']['success'] for e in events))
                self.assertTrue(any(e.get('api')=='RegOpenUserClassesRoot' and e['result']['success'] for e in events))
                self.absent_on_host(key)
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError):
                        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,'TypeLib\\{D43ABC28-9D8D-441D-A9A0-C239C79C0F33}',0,winreg.KEY_READ|view)

    def test_getvalue_documented_results_match_windows_on_raw_values(self):
        def rows(stdout):
            result=[]
            for line in stdout.decode('ascii').splitlines():
                if not line:continue
                head,*raw=line.split();fields=[int(x) for x in head.split(':')]
                result.append((fields,bytes(int(x,16) for x in raw)))
            return result
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'provider_registry_app',extra_arguments=['--matrix'])
                self.absent_on_host(key)
                baseline=subprocess.run([str(root/'App/test.exe'),key,'--matrix'],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(baseline.returncode,0,baseline.stderr);self.absent_on_host(key)
                virtual=self.run_start(root);self.assertEqual(virtual.returncode,0,virtual.stderr)
                expected,actual=rows(baseline.stdout),rows(virtual.stdout)
                self.assertEqual(len(expected),20);self.assertEqual(len(actual),20)
                for (a,ab),(b,bb) in zip(expected,actual):
                    self.assertEqual(a[:2],b[:2],(a,b))
                    if a[1]==0:
                        self.assertEqual(a[2],b[2])
                        # Windows can conservatively report extra string capacity;
                        # bytes after the first terminating NUL are not string payload.
                        if a[2] in (1,2) and ab:
                            def string_bytes(data):
                                for index in range(0,len(data)-1,2):
                                    if data[index:index+2]==b'\0\0':return data[:index+2]
                                return data
                            self.assertEqual(string_bytes(ab),string_bytes(bb))
                            self.assertGreaterEqual(b[3],len(string_bytes(bb)))
                        else:self.assertEqual(ab,bb)
                    elif a[1]==234:
                        self.assertEqual(a[2],b[2]);self.assertGreaterEqual(b[3],8)
                    if a[1]!=0 and ab:self.assertEqual(ab,bb) # ZEROONFAILURE original-capacity clearing
                self.absent_on_host(key)
    def test_early_dllmain_registry_reads_writes_bypass_loader_and_host_passthrough(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                external=self.base/('external-'+arch);external.mkdir()
                plugin=external/'early.dll';shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/early_registry_plugin.dll',plugin)
                root,key=self.bundle(arch,'early_registry_app',diagnostics={'registry_trace':'all'},extra_arguments=[str(plugin)])
                moved=self.base/('Ранний '+arch);root.rename(moved)
                self.absent_on_host(key)
                for _ in range(2):
                    result=self.run_start(moved)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                    self.assertIn(b'EARLY PASS',result.stdout)
                    self.absent_on_host(key)
                calls=[json.loads(line) for f in (moved/'.ntbox/logs').glob('registry-*.jsonl') for line in f.read_text(encoding='utf-8').splitlines()]
                for api,value in (('RegQueryValueExW','answer'),('RegSetValueExW','earlyW'),('RegQueryValueExA','earlyW'),('RegSetValueExA','earlyA')):
                    self.assertTrue(any(e['api']==api and e['value']==value and e['route']=='virtual' and e['result']['success'] for e in calls))
                self.assertTrue(any(e['value']=='ProductName' and e['route']=='host' and e['result']['success'] for e in calls))
    def managed_bundle(self,arch,runtime='v2.0.50727',version='0.0.0.0',file_source=None,discover_managed=False):
        from scripts.build_managed import compiler
        try:csc=compiler()
        except ValueError as error:raise unittest.SkipTest(str(error)) from error
        if not (ROOT/'artifacts/runtime/managed/ntbox_managed.dll').is_file():
            raise unittest.SkipTest('Optional managed bootstrap not built: python scripts/build_managed.py')
        root=self.base/(arch+'-'+runtime);(root/'App/servers').mkdir(parents=True);(root/'App/dependencies').mkdir()
        shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/managed_app.exe',root/'App/test.exe')
        dependency=root/'App/dependencies/ManagedDependency.dll'
        server=root/'App/servers/ManagedServer.dll'
        for source,target,refs in [('managed_dependency.cs',dependency,[]),('managed_server.cs',server,['/reference:'+str(dependency)])]:
            subprocess.run([str(csc),'/nologo','/target:library','/platform:anycpu','/out:'+str(target),*refs,
                            str(ROOT/'tests/runtime/integration'/source)],check=True,capture_output=True)
        config=initialize(root,'App/test.exe','managed-fixture')
        text=config.read_text(encoding='utf-8')
        text=text.replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\Software\\NTBoxManaged_'+uuid.uuid4().hex]))
        text+='\n[[com.classes]]\nclsid = "{B1B2586D-9D61-49CD-8E22-6EF8D055A409}"\nserver = "App/servers/ManagedServer.dll"\nthreading_model = "Both"\n'
        text+='[com.classes.managed]\nassembly_name = "ManagedServer"\nassembly_version = '+json.dumps(version)+'\nclass_name = "NTBoxFixture.Server"\nruntime_version = '+json.dumps(runtime)+'\ndependencies = ["App/dependencies/ManagedDependency.dll"]\n'
        if discover_managed:
            text=text.split('\n[[com.classes]]')[0]+'\n[com]\nregistry_discovery = true\nmanaged_registry_discovery = true\n'
            snapshot=root/'.ntbox/registry/base.reg'
            snapshot.write_text('Windows Registry Editor Version 5.00\n[HKEY_CLASSES_ROOT\\CLSID\\{B1B2586D-9D61-49CD-8E22-6EF8D055A409}\\InprocServer32]\n@="mscoree.dll"\n"Assembly"="ManagedServer, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null"\n"Class"="NTBoxFixture.Server"\n"RuntimeVersion"="v2.0.50727"\n"ThreadingModel"="Both"\n',encoding='utf-8')
        if file_source:
            text+='\n[[redirects]]\nsource = '+json.dumps(str(file_source))+'\ntarget = ".ntbox/state/managed"\n'
        text+='\n[diagnostics]\nregistry_trace = "all"\nfile_trace = "all"\n'
        config.write_text(text,encoding='utf-8');package(config,arch)
        return root

    def managed_absent(self):
        for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
            with self.assertRaises(FileNotFoundError):
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,'CLSID\\{B1B2586D-9D61-49CD-8E22-6EF8D055A409}',0,winreg.KEY_READ|view):pass

    def test_managed_com_local_dependencies_context_threads_and_relocation(self):
        self.managed_absent()
        for arch in ('x86','x64'):
            for runtime in ('v2.0.50727','v4.0.30319'):
                with self.subTest(arch=arch,runtime=runtime):
                    root=self.managed_bundle(arch,runtime)
                    moved=self.base/('Перенос '+root.name);root.rename(moved)
                    for _ in range(2):
                        result=self.run_start(moved)
                        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                        self.assertIn(b'MANAGED PASS',result.stdout)
                    events=[json.loads(line) for log in (moved/'.ntbox/logs').glob('com-*.jsonl') for line in log.read_text(encoding='utf-8').splitlines()]
                    self.assertTrue(any(e['route']=='local' and e['result']['success'] for e in events))
                    self.assertTrue(all(e['mode']=='portable' for e in events))
        self.managed_absent()

    def test_discovered_managed_com_activates_without_explicit_classes(self):
        self.managed_absent()
        for arch in ('x86','x64'):
            root=self.managed_bundle(arch,discover_managed=True)
            moved=self.base/('Discovered тест '+arch);root.rename(moved)
            result=self.run_start(moved)
            self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
            self.assertIn(b'MANAGED PASS',result.stdout)
            report=json.loads((moved/'.ntbox/reports/com-discovery.json').read_text(encoding='utf-8'))
            self.assertEqual(report['resolved_classes'][0]['managed']['dependencies'],['App/dependencies/ManagedDependency.dll'])
        self.managed_absent()

    def test_managed_com_identity_mismatch_is_explicit_failure(self):
        self.managed_absent()
        for arch in ('x86','x64'):
            root=self.managed_bundle(arch,version='1.0.0.0')
            result=self.run_start(root)
            self.assertEqual(result.returncode,3,result.stderr.decode(errors='replace'))
            self.assertIn(b'managed create',result.stderr)
        self.managed_absent()

    def test_managed_system_io_redirects_without_creating_the_host_directory(self):
        for arch in ('x86','x64'):
            for runtime in ('v2.0.50727','v4.0.30319'):
                with self.subTest(arch=arch,runtime=runtime):
                    source=self.base/('Managed host '+arch+runtime)
                    root=self.managed_bundle(arch,runtime,file_source=source)
                    with patch.dict(os.environ,{'NTBOX_MANAGED_FILE':str(source)}):
                        result=self.run_start(root)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertFalse(source.exists())
                    self.assertTrue((root/'.ntbox/state/managed').is_dir())
                    events=[json.loads(line) for path in (root/'.ntbox/logs').glob('files-*.jsonl') for line in path.read_text().splitlines()]
                    self.assertTrue(any(e['api']=='CreateFileW' and e['result']['success'] and e['paths'][0]['route']=='redirect' for e in events))
        self.managed_absent()

    def test_managed_missing_declared_dependency_is_not_ignored(self):
        for arch in ('x86','x64'):
            root=self.managed_bundle(arch)
            (root/'App/dependencies/ManagedDependency.dll').unlink()
            result=self.run_start(root)
            self.assertEqual(result.returncode,3,result.stderr.decode(errors='replace'))

    def test_managed_corrupt_plan_aborts_before_application(self):
        for arch in ('x86','x64'):
            root=self.managed_bundle(arch);plan=root/'.ntbox/com.bin';raw=plan.read_bytes()
            for broken in (raw[:8]+b'\x02\0\0\0'+raw[12:],raw[:12]+b'x\0'+raw[14:],raw[:-1]):
                plan.write_bytes(broken);result=self.run_start(root)
                self.assertEqual(result.returncode,71,result.stderr.decode(errors='replace'))
                self.assertNotIn(b'MANAGED PASS',result.stdout)
    def absent_on_host(self,subkey):
        for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,subkey,0,winreg.KEY_READ|view):
                    self.fail('Virtual fixture leaked to host registry')
            except FileNotFoundError: pass
    def test_capture_uses_host_ignores_virtual_resources_and_propagates_mode(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root=self.base/('capture '+arch); (root/'App').mkdir(parents=True)
                shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/capture_app.exe',root/'App/test.exe')
                config=initialize(root,'App/test.exe','capture-fixture')
                key='Software\\NTBoxCapture_'+uuid.uuid4().hex
                host=self.base/('host-'+arch); host.mkdir(); file=host/'data.txt'; file.write_bytes(b'HOST')
                shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/late_plugin.dll',host/'external.dll')
                (root/'App/data.txt').write_bytes(b'VIRT')
                text=config.read_text(encoding='utf-8').replace('mode = "portable"','mode = "capture"')
                text=text.replace('arguments = []','arguments = '+json.dumps([key,str(file)]))
                text=text.replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+key]))
                text+='\n[[redirects]]\nsource = '+json.dumps(str(host))+'\ntarget = "App"\n'
                text+='\n[[com.classes]]\nclsid = "{B1B2586D-9D61-49CD-8E22-6EF8D055A409}"\nserver = "App/missing.dll"\nthreading_model = "Both"\n'
                config.write_text(text,encoding='utf-8')
                # Capture must package without a virtual base, COM DLL or path overlay.
                (root/'.ntbox/registry/base.reg').unlink(); (root/'.ntbox/registry/paths.json').unlink()
                package(config,arch)
                self.assertFalse((root/'.ntbox/runtime/ntbox_broker.exe').exists())
                self.assertFalse((root/'.ntbox/base.bin').exists())
                self.assertFalse((root/'.ntbox/com.bin').exists())
                self.assertEqual(self.run_start(root).returncode,64)
                moved=self.base/('Захват '+arch); root.rename(moved); root=moved
                self.absent_on_host(key)
                try:
                    result=subprocess.run([str(root/'Start.exe'),'--capture'],cwd=self.base,
                        capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                    view=winreg.KEY_WOW64_32KEY if arch=='x86' else winreg.KEY_WOW64_64KEY
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|view) as handle:
                        self.assertEqual(winreg.QueryValueEx(handle,'parent'),(42,winreg.REG_DWORD))
                        self.assertEqual(winreg.QueryValueEx(handle,'child'),(43,winreg.REG_DWORD))
                        self.assertEqual(winreg.QueryValueEx(handle,'observer'),(43,winreg.REG_DWORD))
                        self.assertEqual(winreg.QueryValueEx(handle,'external'),(1,winreg.REG_DWORD))
                        self.assertEqual(len(winreg.QueryValueEx(handle,'large')[0]),8192)
                    self.assertEqual(file.read_bytes(),b'SEEN')
                    self.assertEqual((root/'App/data.txt').read_bytes(),b'VIRT')
                    self.assertFalse((root/'.ntbox/state').exists())
                    events=[]
                    for log in (root/'.ntbox/logs').glob('*.jsonl'):
                        events.extend(json.loads(line) for line in log.read_text(encoding='utf-8').splitlines())
                    self.assertTrue(events)
                    self.assertTrue(all(e['mode']=='capture' for e in events))
                    registry=[e for e in events if e['event']=='registry']
                    self.assertGreaterEqual(len({e['pid'] for e in registry}),2)
                    self.assertTrue(any(e['api']=='NtQueryValueKey' and e['result']['success'] for e in registry))
                    self.assertTrue(all(e['route'] in ('host','unknown') for e in registry))
                    files=[e for e in events if e['event']=='file']
                    self.assertTrue(files)
                    self.assertTrue(all(p['route']=='direct' for e in files for p in e['paths']))
                    com=[e for e in events if e['event']=='com']
                    self.assertTrue(any(e['api']=='CoGetClassObject' and e['result']['code']==0x80040154 for e in com))
                    self.assertTrue(any(e['result']['success'] for e in com))
                    observed=[json.loads(line) for path in (root/'.ntbox/reports').glob('capture-processes-*.jsonl')
                        for line in path.read_text(encoding='utf-8').splitlines()]
                    self.assertTrue(any(e.get('phase')=='late-injected' and e['code']==0 for e in observed),observed)
                    from ntbox.capture_inventory import analyze
                    inventory=analyze(list((root/'.ntbox/logs').glob('*.jsonl')))
                    self.assertFalse(inventory['trace_incomplete'],inventory['issues'])
                    self.assertTrue(any(r['kind']=='registry' and r['value']=='large' and r['observed_successfully'] for r in inventory['resources']))
                    self.assertTrue(any(r['kind']=='file' and r['observed_successfully'] for r in inventory['resources']))
                    self.assertTrue(any(r['kind']=='com' for r in inventory['resources']))
                    from ntbox.capture_export import export
                    reports=root/'.ntbox/reports'; reports.mkdir(exist_ok=True)
                    inventory_path=reports/'export-inventory.json'
                    inventory_path.write_text(json.dumps(inventory),encoding='utf-8')
                    policy_path=reports/'selection.json'
                    policy_path.write_text(json.dumps(dict(version=1,registry=[dict(key_prefix='HKEY_CURRENT_USER\\'+key,
                        view=32 if arch=='x86' else 64,action='include',reason='Fixture-owned registry')],
                        files=[dict(path_prefix=str(host),action='include',reason='Fixture file')],com=[])),encoding='utf-8')
                    exported=export(inventory_path,policy_path,root/'export')
                    self.assertEqual(exported['status'],'complete',exported['results'])
                    self.assertTrue(any(r.get('type')==winreg.REG_BINARY and r.get('bytes')==8192 for r in exported['results']))
                    self.assertEqual([p.read_bytes() for p in (root/'export/files').iterdir()],[b'SEEN'])
                finally:
                    for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                        try: winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER,key,view,0)
                        except FileNotFoundError: pass
    def test_capture_refuses_missing_or_disabled_logs_before_app(self):
        for case in ('missing','disabled','unwritable'):
            with self.subTest(case=case):
                root=self.base/case; (root/'App').mkdir(parents=True)
                shutil.copy2(ROOT/'artifacts/runtime/native-zig/x64/lifecycle_app.exe',root/'App/test.exe')
                config=initialize(root,'App/test.exe','capture-errors',mode='capture')
                package(config,'x64')
                if case=='missing': (root/'.ntbox/registry-trace.bin').unlink()
                elif case=='disabled':
                    plan=root/'.ntbox/trace.bin'; data=bytearray(plan.read_bytes()); data[4:8]=b'\0'*4; plan.write_bytes(data)
                else: (root/'.ntbox/logs').write_bytes(b'not a directory')
                result=subprocess.run([str(root/'Start.exe'),'--capture'],capture_output=True,timeout=15,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode,71)
                self.assertFalse((root/'App/observed.txt').exists())
    def test_real_win32_calls_persist_without_host_keys(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch); self.absent_on_host(key)
                moved=self.base/('Перенос registry '+arch); shutil.move(root,moved)
                result=self.run_start(moved)
                self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                self.assertIn('old=0 new=1 disposition=1',(moved/'App/registry-result.txt').read_text())
                self.absent_on_host(key)
                result=self.run_start(moved)
                self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                self.assertIn('old=1 new=2 disposition=2',(moved/'App/registry-result.txt').read_text())
                self.absent_on_host(key)
    def test_missing_runtime_never_runs_app(self):
        root,key=self.bundle('x64'); (root/'.ntbox/runtime/ntbox_runtime.dll').unlink()
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)
    def test_invalid_ownership_aborts_before_app(self):
        root,key=self.bundle('x64'); (root/'.ntbox/owned.bin').write_bytes(b'bad')
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_wrong_runtime_architecture_aborts_before_app(self):
        root,key=self.bundle('x64')
        shutil.copy2(ROOT/'artifacts/runtime/native-zig/x86/ntbox_runtime.dll',root/'.ntbox/runtime/ntbox_runtime.dll')
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_empty_ownership_aborts_before_app(self):
        import struct
        root,key=self.bundle('x64'); (root/'.ntbox/owned.bin').write_bytes(struct.pack('<4sI',b'NBO1',0))
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_startup_late_loaded_and_dynamic_exports(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'modules_app')
                self.absent_on_host(key)
                for count in (1,2):
                    result=self.run_start(root)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                    self.assertIn(f'startup={count} late={count}',(root/'App/modules-result.txt').read_text())
                    self.absent_on_host(key)

    def test_native_and_win32_share_handles_and_state(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'native_registry_app')
                for count in (1,2):
                    result=self.run_start(root)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                    self.assertIn(f'old={count-1} new={count}',(root/'App/native-result.txt').read_text())
                    self.absent_on_host(key)

    def test_children_share_registry_context_and_preserve_launch_contract(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'process_app')
                self.absent_on_host(key)
                other='x64' if arch=='x86' else 'x86'
                shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{other}/process_app.exe',root/'App/other.exe')
                moved=self.base/('Дочерние процессы '+arch); shutil.move(root,moved)
                for run in range(2):
                    result=self.run_start(moved)
                    self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                    self.assertIn('children=7 cross-architecture=rejected suspended=preserved environment=preserved',
                                  (moved/'App/process-result.txt').read_text())
                    self.absent_on_host(key)

    def test_seeded_profile_bindings_survive_move_and_cow_deletions(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'profile_app',profile=True)
                self.absent_on_host(key)
                first=self.run_start(root)
                self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                self.assertIn('run=1',(root/'App/profile-result.txt').read_text())
                state=root/'.ntbox/state/registry-test.bin'
                self.assertNotIn(str(root).encode('utf-16-le'),state.read_bytes())
                moved=self.base/('База после переноса '+arch); shutil.move(root,moved)
                # State directories may be reset independently of the saved registry.
                (moved/'.ntbox/state/docs').rmdir()
                second=self.run_start(moved)
                self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                self.assertIn('run=2',(moved/'App/profile-result.txt').read_text())
                self.assertNotIn(str(moved).encode('utf-16-le'),(moved/'.ntbox/state/registry-test.bin').read_bytes())
                self.absent_on_host(key)

    def test_corrupt_initial_base_does_not_run_app(self):
        root,key=self.bundle('x64','profile_app',profile=True)
        blob=bytearray((root/'.ntbox/base.bin').read_bytes()); blob[-1]^=1
        (root/'.ntbox/base.bin').write_bytes(blob)
        result=self.run_start(root)
        self.assertEqual(result.returncode,70)
        self.assertFalse((root/'App/profile-result.txt').exists()); self.absent_on_host(key)

    def test_file_redirects_move_and_persist_without_source_writes(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                source=self.base/('Uncreated original '+arch)
                sibling=Path(str(source)+'Extra'); sibling.mkdir()
                (sibling/'boundary.txt').write_bytes(b'unowned fixture')
                root,key=self.bundle(arch,'files_app',file_source=source)
                (root/'.ntbox/state/specific').mkdir(parents=True)
                self.assertFalse(source.exists())
                first=self.run_start(root)
                self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                self.assertEqual((root/'.ntbox/state/specific/priority.txt').read_bytes(),b'specific')
                self.assertFalse((root/'.ntbox/state/files/nested').exists())
                self.assertFalse(source.exists())
                self.assertTrue((root/'.ntbox/state/files/child.txt').is_file())
                moved=self.base/('Файлы после переноса '+arch); shutil.move(root,moved)
                # Host-only resource must not appear through an owned virtual path.
                source.mkdir(); (source/'missing.txt').write_bytes(b'host-only fixture')
                second=self.run_start(moved)
                self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                self.assertIn('run=2',(moved/'App/files-result.txt').read_text())
                self.assertIn('trace_status=0 dropped=0',(moved/'App/files-result.txt').read_text())
                self.assertFalse((moved/'.ntbox/logs').exists())
                self.assertEqual((moved/'.ntbox/state/files/persistent.txt').read_bytes(),b'\2\0\0\0')
                self.assertEqual([p.name for p in source.iterdir()],['missing.txt'])
                self.assertEqual((source/'missing.txt').read_bytes(),b'host-only fixture')
                self.assertEqual((sibling/'boundary.txt').read_bytes(),b'unowned fixture')
                self.absent_on_host(key)

    def test_corrupt_file_plan_aborts_before_app(self):
        root,key=self.bundle('x64'); (root/'.ntbox/redirects.bin').write_bytes(b'bad')
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_ansi_and_native_files_share_redirects_after_move(self):
        for program,prefix,filename in (('ansi_files_app','ansi-files','ansi-persistent.bin'),
                                        ('native_files_app','native-files','native.bin')):
            for arch in ('x86','x64'):
                with self.subTest(program=program,arch=arch):
                    source=self.base/('Original '+prefix+' '+arch)
                    root,key=self.bundle(arch,program,file_source=source,directory=prefix+' '+arch,diagnostics={'file_trace':'all'})
                    first=self.run_start(root)
                    self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                    self.assertFalse(source.exists())
                    moved=self.base/('Перенос '+prefix+' '+arch); shutil.move(root,moved)
                    source.mkdir(); (source/'missing.txt').write_bytes(b'host-only fixture')
                    second=self.run_start(moved)
                    self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                    self.assertIn('run=2',(moved/f'App/{prefix}-result.txt').read_text())
                    self.assertEqual((moved/'.ntbox/state/files'/filename).read_bytes(),b'\2\0\0\0')
                    self.assertEqual([p.name for p in source.iterdir()],['missing.txt'])
                    self.assertEqual((source/'missing.txt').read_bytes(),b'host-only fixture'); self.absent_on_host(key)
                    events=[json.loads(line) for f in (moved/'.ntbox/logs').glob('files-*.jsonl') for line in f.read_text().splitlines()]
                    self.assertTrue(events)
                    expected_api='CreateFileA' if program=='ansi_files_app' else 'NtCreateFile'
                    self.assertTrue(any(e.get('api')==expected_api and e['result']['success'] for e in events))
                    domain='win32' if program=='ansi_files_app' else 'ntstatus'
                    failures=[e for e in events if not e['result']['success'] and e['result']['domain']==domain]
                    self.assertTrue(failures)
                    if program=='native_files_app':
                        virtual=moved/'.ntbox/state/files'
                        self.assertEqual((virtual/'renamed.bin').read_bytes(),(456).to_bytes(4,'little'))
                        self.assertEqual((virtual/'replace-backup.bin').read_bytes(),(123).to_bytes(4,'little'))
                        self.assertFalse((virtual/'renamed-ex.bin').exists())
                        renames=[e for e in events if e['api']=='NtSetInformationFile' and e['result']['success']]
                        self.assertTrue(any(e['paths'][0].get('route')=='redirect' for e in renames))
                        self.assertTrue(any(e['result']['code']==0xc0000034 for e in failures))
                        self.assertTrue(any(e['api']=='NtCreateFile' and e['last_error']==0x12345678 for e in events))
                        self.assertTrue(any(e['paths'][0].get('root_path') for e in events))

    def test_short_dos_alias_routes_long_and_short_requests(self):
        import ctypes
        from ctypes import wintypes
        short_name = ctypes.windll.kernel32.GetShortPathNameW
        short_name.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
        short_name.restype = wintypes.DWORD
        parent = self.base.resolve() / 'Long directory for DOS alias'
        parent.mkdir()
        buffer = ctypes.create_unicode_buffer(32768)
        length = short_name(str(parent), buffer, len(buffer))
        if not 0 < length < len(buffer) or '~' not in buffer.value or str(parent).lower() == buffer.value.lower():
            self.skipTest('No distinct DOS 8.3 alias on the test volume')
        short_parent = Path(buffer.value)
        self.assertTrue(short_parent.samefile(parent))
        for arch in ('x86','x64'):
            for using_short_rule in (False,True):
                with self.subTest(arch=arch, short_rule=using_short_rule):
                    leaf = f'Missing source {arch} {int(using_short_rule)}'
                    source = (short_parent if using_short_rule else parent) / leaf
                    request = (parent if using_short_rule else short_parent) / leaf
                    with patch(__name__ + '.package'):
                        root,key = self.bundle(arch,'native_files_app',file_source=source,
                                               directory=f'alias {arch} {int(using_short_rule)}')
                    config = root/'ntbox.toml'
                    text = config.read_text(encoding='utf-8')
                    original = 'arguments = '+json.dumps([str(source)])
                    self.assertIn(original,text)
                    config.write_text(text.replace(original,'arguments = '+json.dumps([str(request)]),1),encoding='utf-8')
                    package(config,arch)
                    result = self.run_start(root)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertFalse((parent/leaf).exists())
                    self.assertEqual((root/'.ntbox/state/files/native.bin').read_bytes(),b'\1\0\0\0')
                    self.absent_on_host(key)

    def trace_fixture(self,arch,mode,limit=16777216,logs=None):
        source=self.base/('Trace source '+arch)
        sibling=Path(str(source)+'Extra'); sibling.mkdir(); (sibling/'boundary.txt').write_bytes(b'fixture')
        root,key=self.bundle(arch,'files_app',file_source=source,logs=logs,
            diagnostics={'file_trace':mode,'file_trace_max_bytes':limit})
        (root/'.ntbox/state/specific').mkdir(parents=True)
        return root,key,source

    def test_file_trace_concurrency_children_json_and_move(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key,source=self.trace_fixture(arch,'all',logs='reports/диагностика')
                self.assertEqual(self.run_start(root).returncode,0)
                self.assertIn('trace_status=0 dropped=0',(root/'App/files-result.txt').read_text())
                self.assertFalse(source.exists()); moved=self.base/('Trace перенос '+arch); shutil.move(root,moved)
                self.assertEqual(self.run_start(moved).returncode,0)
                files=list((moved/'reports/диагностика').glob('files-*.jsonl')); self.assertEqual(len(files),4)
                pids=set(); events=[]
                for f in files:
                    records=[json.loads(line) for line in f.read_text().splitlines()]
                    self.assertTrue(records); self.assertTrue(all(e['event']=='file' for e in records))
                    self.assertEqual([e['sequence'] for e in records],list(range(1,len(records)+1)))
                    self.assertEqual(len({e['pid'] for e in records}),1)
                    pids.add(records[0]['pid']); events+=records
                self.assertEqual(len(pids),4)
                self.assertTrue(any('данные.txt' in e['paths'][0]['requested'] for e in events))
                self.assertTrue(any('\n\t"' in e['paths'][0]['requested'] for e in events))
                self.assertTrue(any(e['paths'][0]['route']=='direct' for e in events))
                self.assertTrue(any(e['paths'][0]['route']=='redirect' and str(moved) in e['paths'][0]['resolved'] for e in events))
                self.assertTrue(any(e['phase']=='routing' and e['result']['code']==50 for e in events))
                self.assertTrue(any(e['result']=={'domain':'win32','success':False,'code':2} for e in events))
                self.assertTrue(any(len({e['tid'] for e in events if e['pid']==pid})>=5 for pid in pids))
                self.assertFalse(source.exists()); self.absent_on_host(key)

    def test_file_trace_failure_filter(self):
        root,key,source=self.trace_fixture('x64','failures')
        self.assertEqual(self.run_start(root).returncode,0)
        records=[json.loads(line) for f in (root/'.ntbox/logs').glob('files-*.jsonl') for line in f.read_text().splitlines()]
        self.assertTrue(records); self.assertTrue(all(not e['result']['success'] for e in records))
        self.assertFalse(source.exists()); self.absent_on_host(key)

    def test_file_trace_cap_preserves_program_result(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key,source=self.trace_fixture(arch,'all',limit=1024)
                self.assertEqual(self.run_start(root).returncode,0)
                self.assertIn('trace_status=111',(root/'App/files-result.txt').read_text())
                markers=[]
                for f in (root/'.ntbox/logs').glob('files-*.jsonl'):
                    self.assertLessEqual(f.stat().st_size,1024)
                    records=[json.loads(line) for line in f.read_text().splitlines()]
                    markers.extend(e for e in records if e['event']=='limit')
                self.assertTrue(markers)
                self.assertFalse(source.exists()); self.absent_on_host(key)

    def test_file_trace_unwritable_directory_does_not_break_app(self):
        root,key,source=self.trace_fixture('x64','all')
        (root/'.ntbox/logs').write_bytes(b'blocking fixture')
        self.assertEqual(self.run_start(root).returncode,0)
        self.assertNotIn('trace_status=0 ',(root/'App/files-result.txt').read_text())
        self.assertEqual((root/'.ntbox/logs').read_bytes(),b'blocking fixture')
        self.assertFalse(source.exists()); self.absent_on_host(key)

    def test_invalid_trace_plan_aborts_before_app(self):
        root,key=self.bundle('x64'); (root/'.ntbox/trace.bin').write_bytes(b'bad')
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_registry_trace_win32_nt_children_and_move(self):
        for program in ('registry_app','native_registry_app','process_app','modules_app'):
            for arch in ('x86','x64'):
                with self.subTest(program=program,arch=arch):
                    root,key=self.bundle(arch,program,directory=program+' '+arch,diagnostics={'registry_trace':'all'})
                    if program=='process_app':
                        other='x64' if arch=='x86' else 'x86'
                        shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{other}/process_app.exe',root/'App/other.exe')
                    first=self.run_start(root)
                    self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                    moved=self.base/('Registry перенос '+program+' '+arch); shutil.move(root,moved)
                    second=self.run_start(moved)
                    self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                    files=list((moved/'.ntbox/logs').glob('registry-*.jsonl')); self.assertGreaterEqual(len(files),2)
                    events=[]
                    for f in files:
                        records=[json.loads(line) for line in f.read_text().splitlines()]
                        self.assertTrue(records); self.assertTrue(all(e['event']=='registry' for e in records))
                        self.assertEqual([e['sequence'] for e in records],list(range(1,len(records)+1)))
                        events+=records
                    self.assertFalse(list((moved/'.ntbox/logs').glob('files-*.jsonl')))
                    self.assertTrue(any(e['route']=='virtual' and key in (e['key'] or '') for e in events))
                    self.assertNotIn('Значение',json.dumps(events,ensure_ascii=False))
                    if program=='registry_app':
                        self.assertTrue({32,64}.issubset({e['view'] for e in events if e['route']=='virtual'}))
                        self.assertTrue(any(e['value']=='текст' for e in events))
                        self.assertTrue(any(e['value']=='' and e['type']==3 and e['bytes']==3 for e in events if e['api']=='RegSetValueExW'))
                        self.assertTrue(any(e['route']=='host' and 'Microsoft' in (e['key'] or '') for e in events))
                        self.assertTrue(any(e['result']['code']==2 for e in events))
                    if program=='native_registry_app':
                        creates=[e for e in events if e['api']=='NtCreateKey' and e['key']=='HKEY_CURRENT_USER\\'+key]
                        self.assertEqual(len(creates),2)
                        self.assertFalse(any(e['api']=='RegCreateKeyExW' for e in events))
                        self.assertTrue(any(e['api']=='NtQueryValueKey' and e['value']=='counter' and e['result']['domain']=='ntstatus' for e in events))
                        self.assertTrue(any(e['result']['code']==0xc0000023 for e in events))
                        self.assertTrue(any(e['route']=='host' and e['api']=='NtQueryValueKey' for e in events))
                        self.assertTrue(all(e['route']!='unknown' for e in events if e['api']=='NtClose'))
                    if program=='process_app': self.assertGreater(len({e['pid'] for e in events}),2)
                    if program=='modules_app': self.assertGreater(len({e['tid'] for e in events}),2)
                    self.absent_on_host(key)

    def test_registry_trace_filter_cap_and_unwritable_directory(self):
        for mode,limit,blocked in (('failures',16777216,False),('all',1024,False),('all',16777216,True)):
            with self.subTest(mode=mode,limit=limit,blocked=blocked):
                root,key=self.bundle('x64',directory=str(limit)+mode+str(blocked),
                    diagnostics={'registry_trace':mode,'registry_trace_max_bytes':limit})
                if blocked: (root/'.ntbox/logs').write_bytes(b'blocking fixture')
                result=self.run_start(root); self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                if blocked: self.assertEqual((root/'.ntbox/logs').read_bytes(),b'blocking fixture')
                else:
                    files=list((root/'.ntbox/logs').glob('registry-*.jsonl')); self.assertEqual(len(files),1)
                    records=[json.loads(line) for line in files[0].read_text().splitlines()]
                    if mode=='failures': self.assertTrue(records); self.assertTrue(all(not e['result']['success'] for e in records))
                    if limit==1024: self.assertLessEqual(files[0].stat().st_size,1024); self.assertEqual(records[-1]['event'],'limit')
                self.absent_on_host(key)

    def test_invalid_registry_trace_plan_aborts_before_app(self):
        root,key=self.bundle('x64'); (root/'.ntbox/registry-trace.bin').write_bytes(b'bad')
        self.assertEqual(self.run_start(root).returncode,71)
        self.assertFalse((root/'App/registry-result.txt').exists()); self.absent_on_host(key)

    def test_local_com_activation_factory_threads_move_and_host_registry_absence(self):
        clsid=r'CLSID\{B1B2586D-9D61-49CD-8E22-6EF8D055A409}'
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError): winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,clsid,0,winreg.KEY_READ|view)
                root,key=self.bundle(arch,'com_app',com=True,diagnostics={'registry_trace':'all'})
                moved=self.base/('COM перенос '+arch); shutil.move(root,moved)
                for _ in range(2):
                    result=self.run_start(moved); self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                self.assertEqual((moved/'App/com-result.txt').read_text(),'PASS\n')
                com_calls=[json.loads(line) for f in (moved/'.ntbox/logs').glob('com-*.jsonl') for line in f.read_text(encoding='utf-8').splitlines()]
                local_success=[e for e in com_calls if e['route']=='local' and e['result']['success']]
                self.assertTrue(local_success)
                self.assertTrue(all(Path(e['interface_module'])==moved/'App/COM сервер/com_server.dll' for e in local_success))
                self.assertTrue(any(e['route']=='host' and e['result']['success'] and e['interface_module'] for e in com_calls))
                self.assertTrue(all(e['interface_module'] is None for e in com_calls if not e['result']['success']))
                calls=[json.loads(line) for f in (moved/'.ntbox/logs').glob('registry-*.jsonl') for line in f.read_text().splitlines()]
                self.assertGreaterEqual(sum(e['api']=='RegQueryValueExW' and e['value']=='answer' and e['result']['success'] for e in calls),12)
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError): winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,clsid,0,winreg.KEY_READ|view)
                self.absent_on_host(key)

    def test_malformed_com_plan_or_manifest_aborts_before_app(self):
        for target in ('.ntbox/com.bin','App/COM сервер/ntbox-com-b1b2586d9d6149cd8e226ef8d055a409.manifest'):
            with self.subTest(target=target):
                root,key=self.bundle('x64','com_app',com=True,directory=target.replace('/','-'))
                (root/target).write_bytes(b'bad')
                self.assertEqual(self.run_start(root).returncode,71)
                self.assertFalse((root/'App/com-result.txt').exists()); self.absent_on_host(key)

    def test_registry_discovery_many_classes_activation_and_relocation(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'com_app',com='registry')
                report=json.loads((root/'.ntbox/reports/com-discovery.json').read_text())
                self.assertEqual(len(report['resolved_classes']),161)
                moved=self.base/('Registry COM перенос '+arch);root.rename(moved)
                result=self.run_start(moved)
                self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
                self.assertEqual((moved/'App/com-result.txt').read_text(),'PASS\n')
                self.absent_on_host(key)
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError):
                        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,r'CLSID\{B1B2586D-9D61-49CD-8E22-6EF8D055A409}',0,winreg.KEY_READ|view)

    def test_registry_info_base_cow_views_access_and_move(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'registry_info_app',profile=True,diagnostics={'registry_trace':'all'})
                first=self.run_start(root); self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                moved=self.base/('Метаданные '+arch); shutil.move(root,moved)
                second=self.run_start(moved); self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                self.assertEqual((moved/'App/registry-info-result.txt').read_text(),'PASS\n')
                events=[json.loads(line) for f in (moved/'.ntbox/logs').glob('registry-*.jsonl') for line in f.read_text().splitlines()]
                calls=[e for e in events if e['api']=='RegQueryInfoKeyW']
                self.assertTrue(any(e['route']=='host' and e['result']['success'] for e in calls))
                self.assertTrue({32,64}.issubset({e['view'] for e in calls if e['route']=='virtual'}))
                self.assertTrue({0,5,6,50,87,1018}.issubset({e['result']['code'] for e in calls}))
                self.absent_on_host(key)

    def test_ansi_registry_strings_types_views_and_move(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root,key=self.bundle(arch,'ansi_registry_app',diagnostics={'registry_trace':'all'})
                first=self.run_start(root); self.assertEqual(first.returncode,0,first.stderr.decode(errors='replace'))
                moved=self.base/('ANSI реестр '+arch); shutil.move(root,moved)
                second=self.run_start(moved); self.assertEqual(second.returncode,0,second.stderr.decode(errors='replace'))
                self.assertIn('run=2',(moved/'App/ansi-registry-result.txt').read_text())
                events=[json.loads(line) for f in (moved/'.ntbox/logs').glob('registry-*.jsonl') for line in f.read_text().splitlines()]
                for api in ('RegOpenKeyExA','RegCreateKeyExA','RegSetValueExA','RegQueryValueExA','RegDeleteKeyA','RegDeleteValueA'):
                    self.assertTrue(any(e['api']==api and e['result']['success'] for e in events),api)
                self.assertTrue({32,64}.issubset({e['view'] for e in events if e['route']=='virtual'}))
                self.assertTrue(any(e['api']=='RegQueryValueExA' and e['result']['code']==234 for e in events))
                self.assertFalse(any(e['api']=='RegSetValueExW' for e in events))
                self.absent_on_host(key)


if __name__=='__main__': unittest.main(verbosity=2)
