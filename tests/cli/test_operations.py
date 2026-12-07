import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import tempfile
import unittest
import uuid
import zipfile

from ntbox.bundle import initialize

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name=='nt','Windows operation tool')
class OperationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts.build_operations import build
        from scripts.build_studio import build as studio
        try:studio();cls.exe=build()
        except ValueError as error:raise unittest.SkipTest(str(error))

    def invoke(self,*args,code=0,exe=None):
        run=subprocess.run([str(exe or self.exe),*map(str,args)],capture_output=True,encoding='utf-8',timeout=45)
        self.assertEqual(run.returncode,code,run.stdout+run.stderr)
        self.assertEqual(run.stderr,'')
        return json.loads(run.stdout)

    def fixture(self,base,arch='x86'):
        root=base/'Source тест';(root/'App').mkdir(parents=True)
        app=ROOT/'artifacts/runtime/native-zig'/arch/'registry_app.exe'
        if not app.is_file():self.skipTest('Build native fixtures first')
        shutil.copy2(app,root/'App/main.exe')
        config=initialize(root,'App/main.exe','operation fixture')
        key='Software\\NTBoxOperations_'+uuid.uuid4().hex
        text=config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"')
        text=text.replace('arguments = []','arguments = '+json.dumps([key]))
        text=text.replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+key]))
        config.write_text(text,encoding='utf-8')
        return root,key

    def test_shared_check_accepts_process_profile_and_rejects_missing_policy(self):
        from tools.package_lifecycle import package
        with tempfile.TemporaryDirectory() as name:
            root,_=self.fixture(Path(name));config=root/'ntbox.toml'
            config.write_text(config.read_text(encoding='utf-8')+'\n[processes]\nrestricted_token = "host"\nprefer_system32 = true\n',encoding='utf-8')
            package(config,'x86')
            self.assertEqual(self.invoke('check','--bundle',root,'--no-history')['status'],'completed')
            (root/'.ntbox/processes.bin').unlink()
            self.assertEqual(self.invoke('check','--bundle',root,'--no-history',code=2)['status'],'failed')

    def test_package_explicit_project_identity_survives_backend_and_shared_check(self):
        from ntbox.project_identity import read, new_record, write_new
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base);source=read(root/'.ntbox/project.json',portable=True)
            project=base/'project.json';write_new(project,new_record('Explicit project',project_id=source['project_id']),portable=False)
            output=base/'Output'
            result=self.invoke('package','--bundle',root,'--output',output,'--project-file',project,
                '--backend',ROOT/'src/management/tools/operations_backend.py','--python',sys.executable,'--no-history')
            self.assertEqual(result['result']['project_id'],source['project_id'])
            built=read(output/'.ntbox/project.json',portable=True)
            self.assertEqual(built['project_id'],source['project_id'])
            self.assertNotEqual(built['build_id'],source['build_id'])
            self.assertEqual(self.invoke('check','--bundle',output,'--no-history')['status'],'completed')
            before=(output/'.ntbox/project.json').read_bytes();(output/'.ntbox/project.json').unlink()
            self.assertEqual(self.invoke('check','--bundle',output,'--no-history',code=2)['status'],'failed')
            (output/'.ntbox/project.json').write_bytes(before)

    def test_shared_check_recognizes_direct_bootstrap_without_launcher(self):
        from tools.package_lifecycle import package
        from scripts.build_proxy import build
        build('x64',definition=ROOT/'src/runtime/bootstrap/dwrite.def',dll_name='DWRITE.dll',export_wrapper=ROOT/'src/runtime/bootstrap/dwrite.c')
        with tempfile.TemporaryDirectory() as name:
            root,_=self.fixture(Path(name),'x64');config=root/'ntbox.toml'
            shutil.copy2(ROOT/'artifacts/runtime/proxy-x64/DWRITE.dll',root/'App/DWRITE.dll')
            text=config.read_text(encoding='utf-8');text='\n'.join('arguments = []' if line.startswith('arguments = ') else line for line in text.splitlines())+'\n'
            text=text.replace('children = "inherit"','children = "inherit"\nbootstrap = "export-proxy"\nbootstrap_dll = "App/DWRITE.dll"')
            config.write_text(text+'\n[processes]\nrestricted_token = "host"\nprefer_system32 = true\n',encoding='utf-8');package(config,'x64')
            self.assertFalse((root/'Start.exe').exists())
            self.assertEqual(self.invoke('check','--bundle',root,'--no-history')['status'],'completed')

    def test_json_errors_and_capabilities_without_gui(self):
        report=self.invoke('capabilities');self.assertIn('update',report['standalone'])
        self.assertIn('prepare',report['requires_backend'])
        for args in [('check','--wrong'),('check','--apply'),('check','--bundle','one','--bundle','two')]:
            result=self.invoke(*args,code=1);self.assertEqual(result['status'],'failed');self.assertTrue(result['errors'])

    def test_shared_named_export_check_requires_matching_target_plan(self):
        from tools.package_lifecycle import package
        from scripts.build_proxy import build
        folder=build('x64',definition=ROOT/'src/runtime/bootstrap/dwrite.def',dll_name='DWRITE.dll',export_wrapper=ROOT/'src/runtime/bootstrap/dwrite.c',entry_mode='named-export')
        with tempfile.TemporaryDirectory() as name:
            root,_=self.fixture(Path(name),'x64');config=root/'ntbox.toml'
            shutil.copy2(folder/'DWRITE.dll',root/'App/DWRITE.dll');shutil.copy2(root/'App/main.exe',root/'App/parent.dll')
            text=config.read_text(encoding='utf-8');text=text.replace(next(line for line in text.splitlines() if line.startswith('arguments =')),'arguments = []')
            text=text.replace('children = "inherit"','children = "inherit"\nbootstrap = "named-export"\nbootstrap_dll = "App/DWRITE.dll"\nbootstrap_module = "App/parent.dll"\nbootstrap_export = "StartMain"')
            config.write_text(text,encoding='utf-8');package(config,'x64');self.assertFalse((root/'Start.exe').exists())
            self.assertEqual(self.invoke('check','--bundle',root,'--no-history')['status'],'completed')
            path=root/'.ntbox/bootstrap.bin';original=path.read_bytes()
            for data in [None,b'',original[:8]+b'x'*32+original[40:],original[:2088]+b'OtherMain'+b'\0'*(128-9)]:
                if data is None:path.unlink(missing_ok=True)
                else:path.write_bytes(data)
                self.assertEqual(self.invoke('check','--bundle',root,'--no-history',code=2)['status'],'failed')
            path.write_bytes(original);config.write_text(text.replace('StartMain','bad.name'),encoding='utf-8')
            self.assertEqual(self.invoke('check','--bundle',root,'--no-history',code=2)['status'],'failed')

    def test_com_closure_headless_operation_and_trace_arguments(self):
        from test_com_closure import ComClosureTests
        fixture=ComClosureTests();fixture.setUp()
        try:
            root=fixture.root;inventory=root/'inventory.json';snapshot=root/'physical.json'
            inventory.write_text(json.dumps(fixture.inventory),encoding='utf-8')
            snapshot.write_text(json.dumps(fixture.snapshot()),encoding='utf-8')
            output=root/'Closure'
            result=self.capture_invoke('com-closure',root,'--inventory',inventory,'--snapshot',snapshot,'--arch','x86','--output',output)
            self.assertEqual(result['result']['summary'],{'selected':1})
            self.assertFalse(result['result']['active_profile_changed'])
            self.assertEqual(len(result['artifacts']),3)
            result=self.capture_invoke('com-closure',root,'--inventory',inventory,'--snapshot',snapshot,'--arch','x86','--output',root/'Invalid','--pids','10',code=1)
            self.assertEqual(result['status'],'failed');self.assertFalse((root/'Invalid').exists())
            self.assertIn('com-closure',self.invoke('capabilities')['requires_backend'])
            before=fixture.snapshot()
            for record in before['roots']:record['keys']=[]
            baseline=root/'before.json';baseline.write_text(json.dumps(before),encoding='utf-8')
            draft=root/'ComDraft'
            result=self.capture_invoke('profile-from-com',root,'--inventory',inventory,'--baseline',baseline,'--working',snapshot,'--arch','x86','--output',draft)
            self.assertEqual(result['result']['summary'],{'include':1})
            from tools.studio_backend import read_draft
            _,data,_,candidate=read_draft(draft/'ntbox.toml')
            self.assertTrue(candidate['expected_files']);self.assertTrue(data['registry']['owned_keys'])
            result=self.capture_invoke('profile-from-com',root,'--inventory',inventory,'--baseline',baseline,'--working',snapshot,'--arch','x86','--draft',draft/'ntbox.toml','--output',root/'ComDraft2')
            self.assertEqual(result['result']['summary'],{'include':1})
            self.assertIn('profile-from-com',self.invoke('capabilities')['requires_backend'])
        finally:fixture.doCleanups()

    def test_missing_config_does_not_create_fake_bundle_or_history(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            result=self.invoke('check','--bundle',root,code=2)
            self.assertEqual(result['status'],'failed');self.assertEqual(list(root.iterdir()),[])

    def test_standalone_check_history_readonly_and_foreign_task_retention(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base);shutil.copy2(self.exe,root/'NTBox Studio CLI.exe')
            original=(root/'ntbox.toml').read_bytes()
            result=self.invoke('check','--no-history',exe=root/'NTBox Studio CLI.exe',code=2)
            self.assertFalse((root/'.ntbox/tasks').exists())
            result=self.invoke('check',exe=root/'NTBox Studio CLI.exe',code=2)
            self.assertEqual(result['progress'],100);self.assertTrue(result['errors'])
            tasks=self.invoke('tasks','--bundle',root,'--task-id',result['task_id'])['tasks']
            self.assertEqual(len(tasks),1);self.assertEqual(tasks[0]['task_id'],result['task_id'])
            folder=root/'.ntbox/tasks';(folder/'foreign.json').write_text('{"task_id":"foreign","status":"completed"}')
            (folder/'broken.json').write_text('not json')
            for i in range(45):
                data=dict(result,task_id='old-'+str(i),started_utc='2000-01-01T00:00:00Z')
                (folder/(data['task_id']+'.json')).write_text(json.dumps(data))
            self.invoke('check','--bundle',str(root)+os.sep,code=2)
            self.assertEqual(len(self.invoke('tasks','--bundle',root)['tasks']),40)
            self.assertTrue((folder/'foreign.json').exists());self.assertTrue((folder/'broken.json').exists())
            self.assertEqual((root/'ntbox.toml').read_bytes(),original)

    def test_backend_missing_is_explicit_and_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base);output=base/'not-created'
            result=self.invoke('prepare-profile','--bundle',root,'--output',output,code=1)
            self.assertIn('backend_unavailable',' '.join(result['errors']));self.assertFalse(output.exists())

    def capture_fixture(self,base):
        root,_=self.fixture(base)
        logs=base/'Capture logs';logs.mkdir()
        source=base/'data.bin';source.write_bytes(b'\x00\xffcaptured resource')
        event=dict(version=1,event='file',mode='capture',api='CreateFileW',pid=123,
            paths=[dict(requested=str(source),resolved=str(source),route='direct')],
            result=dict(domain='win32',success=True,code=0))
        log=logs/'files-123.jsonl';log.write_text(json.dumps(event)+'\n',encoding='utf-8')
        selection=base/'selection.json'
        selection.write_text(json.dumps(dict(version=1,registry=[],com=[],files=[dict(
            path_prefix=str(source),action='include',reason='Owned fixture resource')])),encoding='utf-8')
        return root,logs,source,log,selection

    def capture_invoke(self,operation,root,*args,code=0):
        return self.invoke(operation,'--bundle',root,'--backend',ROOT/'src/management/tools/operations_backend.py',*args,code=code)

    def test_capture_pipeline_preserves_profile_and_host_and_is_visible_in_studio(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            config=(root/'ntbox.toml').read_bytes();original=source.read_bytes();raw_log=log.read_bytes()
            inventory=base/'inventory.json'
            result=self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
            self.assertEqual(result['result']['resources'],1)
            self.assertFalse(result['result']['resource_bytes_captured'])
            self.assertTrue(inventory.with_suffix('.md').exists())
            # Shared API accepts explicit Capture logs even when this bundle is portable.
            plan=base/'plan.json'
            result=self.capture_invoke('capture-plan',root,'--inventory',inventory,'--selection',selection,'--output',plan)
            self.assertEqual(result['result']['included'],1);self.assertEqual(result['result']['blocked'],0)
            output=base/'Archive'
            result=self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selection,'--output',output)
            self.assertEqual(result['result']['export_status'],'complete')
            self.assertFalse(result['result']['portable_created'])
            self.assertEqual([p.read_bytes() for p in (output/'files').iterdir()],[original])
            self.assertEqual((root/'ntbox.toml').read_bytes(),config)
            self.assertEqual(source.read_bytes(),original);self.assertEqual(log.read_bytes(),raw_log)
            view=base/'view.json'
            run=subprocess.run([str(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe'),'--tasks-ui-test',str(root/'ntbox.toml'),str(view)],timeout=20)
            self.assertEqual(run.returncode,0)
            data=json.loads(view.read_bytes());self.assertEqual(data['task_id'],result['task_id'])
            self.assertIn('manifest.json',data['detail']);self.assertEqual(data['count'],3)
            # Existing outputs are never overwritten.
            before=inventory.read_bytes()
            failed=self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory,code=1)
            self.assertEqual(failed['status'],'failed');self.assertEqual(inventory.read_bytes(),before)

    def test_capture_incomplete_has_failed_task_with_saved_artifact(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            # Valid portable events still cannot masquerade as a Capture trace.
            log.write_text(log.read_text().replace('"capture"','"portable"'),encoding='utf-8')
            inventory=base/'incomplete.json'
            result=self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory,code=1)
            self.assertEqual(result['error_code'],'incomplete_capture');self.assertIn(str(inventory),result['artifacts'])
            self.assertTrue(inventory.exists())
            output=base/'Rejected'
            self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selection,'--output',output,code=1)
            self.assertFalse(output.exists())

    def test_capture_stale_evidence_is_rejected_and_partial_export_is_failed(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            inventory=base/'inventory.json'
            self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
            source.unlink()  # It existed during Capture but is absent at export time.
            output=base/'Partial'
            result=self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selection,'--output',output,code=1)
            self.assertEqual(result['error_code'],'partial_export')
            self.assertTrue((output/'INCOMPLETE').exists());self.assertIn(str(output/'manifest.json'),result['artifacts'])
            with log.open('a',encoding='utf-8') as stream:stream.write('\n')
            plan=base/'stale.json'
            self.capture_invoke('capture-plan',root,'--inventory',inventory,'--selection',selection,'--output',plan,code=1)
            self.assertFalse(plan.exists())

    def test_capture_missing_arguments_and_empty_logs_are_explicit(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            output=base/'missing.json'
            result=self.capture_invoke('capture-inventory',root,'--output',output,code=1)
            self.assertEqual(result['error_code'],'invalid_arguments');self.assertFalse(output.exists())
            result=self.invoke('capture-plan','--bundle',root,'--inventory',base/'x','--selection',selection,'--output',output,code=1)
            self.assertEqual(result['error_code'],'backend_unavailable')
            log.unlink()
            result=self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',output,code=1)
            self.assertEqual(result['error_code'],'incomplete_capture');self.assertEqual(result['result']['events'],0)

    def test_environment_pipeline_matches_bytes_and_absence_and_is_visible_in_studio(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            config=(root/'ntbox.toml').read_bytes();inventory=base/'inventory.json'
            self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
            original=source.read_bytes()
            source.unlink()
            baseline=base/'baseline.json'
            result=self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture baseline (not clean Windows)','--output',baseline)
            self.assertEqual(result['result']['scope'],'exact-traced-resources-only')
            self.assertEqual(json.loads(baseline.read_bytes())['resources'][0]['status'],'missing')
            source.write_bytes(original)
            working=base/'working.json'
            self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture working','--output',working)
            difference=base/'diff.json'
            result=self.capture_invoke('environment-compare',root,'--baseline',baseline,'--working',working,'--output',difference)
            self.assertEqual(result['result']['summary'],{'virtualize-candidate':1})
            self.assertFalse(result['result']['automatic_routing_applied'])
            self.assertEqual(result['result']['sources']['baseline']['sha256'],hashlib.sha256(baseline.read_bytes()).hexdigest())
            view=base/'view.json'
            run=subprocess.run([str(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe'),'--tasks-ui-test',str(root/'ntbox.toml'),str(view)],timeout=20)
            self.assertEqual(run.returncode,0)
            data=json.loads(view.read_bytes());self.assertEqual(data['task_id'],result['task_id']);self.assertIn('diff.json',data['detail'])
            # Offline comparison still works after the original logs and host file disappear.
            log.unlink();source.unlink()
            result=self.capture_invoke('environment-compare',root,'--baseline',working,'--working',working,'--output',base/'identical.json')
            self.assertEqual(result['result']['summary'],{'host-candidate':1})
            source.write_bytes(b'changed')
            changed=base/'changed.json'
            # Sampling only needs the portable inventory, not source trace files on this machine.
            self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','changed fixture','--output',changed)
            result=self.capture_invoke('environment-compare',root,'--baseline',working,'--working',changed,'--output',base/'different.json')
            self.assertEqual(result['result']['summary'],{'virtualize-candidate':1})
            self.assertEqual((root/'ntbox.toml').read_bytes(),config);self.assertEqual(source.read_bytes(),b'changed')
            before=baseline.read_bytes()
            self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','no overwrite','--output',baseline,code=1)
            self.assertEqual(baseline.read_bytes(),before)

    def test_environment_incomplete_and_mismatched_evidence_are_explicit(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
            inventory=base/'inventory.json'
            self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
            first=base/'first.json'
            self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture','--output',first)
            # Same resources, different inventory bytes: must not be silently aligned.
            with inventory.open('ab') as stream:stream.write(b'\n')
            second=base/'second.json'
            self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture','--output',second)
            output=base/'rejected.json'
            self.capture_invoke('environment-compare',root,'--baseline',first,'--working',second,'--output',output,code=1)
            self.assertFalse(output.exists())
            report=json.loads(inventory.read_bytes());report['trace_incomplete']=True
            inventory.write_text(json.dumps(report),encoding='utf-8')
            partial=base/'partial.json'
            result=self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','incomplete fixture','--output',partial,code=1)
            self.assertEqual(result['error_code'],'incomplete_capture');self.assertIn(str(partial),result['artifacts'])
            result=self.capture_invoke('environment-compare',root,'--baseline',partial,'--working',partial,'--output',base/'review.json',code=1)
            self.assertEqual(result['error_code'],'incomplete_capture');self.assertEqual(result['result']['summary'],{'review':1})

    def test_registry_snapshot_before_inventory_and_offline_comparison(self):
        from ntbox.registry_snapshot import capture
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,key=self.fixture(base)
            scopes=[dict(hive='HKEY_CURRENT_USER',subkey=key,view=v) for v in (32,64)]
            policy=base/'scopes.json';policy.write_text(json.dumps(scopes),encoding='utf-8')
            before=base/'before.json'
            result=self.capture_invoke('registry-snapshot',root,'--scopes',policy,'--label','current host, not clean','--output',before)
            self.assertEqual(result['result']['keys'],0);self.assertTrue(result['result']['complete'])
            # Synthetic installed data, never registered in the host registry.
            after=base/'after.json'
            report=capture(scopes,'synthetic installed state',lambda hive,path,view:([dict(
                path=hive+'\\'+path,values=[dict(name='',type=99,data_hex='00ff')])],[]))
            after.write_text(json.dumps(report),encoding='utf-8')
            diff=base/'diff.json'
            result=self.capture_invoke('registry-compare',root,'--baseline',before,'--working',after,'--output',diff)
            self.assertEqual(result['result']['added_keys'],2);self.assertEqual(result['result']['changed_values'],2)
            changes=json.loads(diff.read_bytes())['values']
            self.assertEqual({r['after']['view'] for r in changes},{32,64})
            self.assertTrue(all(r['after']['type']==99 and r['after']['data_hex']=='00ff' for r in changes))
            report['complete']=False;report['issues']=[dict(path='denied',code=5)]
            after.write_text(json.dumps(report),encoding='utf-8')
            result=self.capture_invoke('registry-compare',root,'--baseline',before,'--working',after,'--output',base/'partial.json',code=1)
            self.assertEqual(result['error_code'],'incomplete_snapshot');self.assertTrue(result['artifacts'])
            report['complete']='false';after.write_text(json.dumps(report),encoding='utf-8')
            output=base/'invalid.json'
            self.capture_invoke('registry-compare',root,'--baseline',before,'--working',after,'--output',output,code=1)
            self.assertFalse(output.exists())

    def test_comparison_selection_export_draft_and_portable_form_one_pipeline(self):
        import tomllib
        for arch in ('x86','x64'):
            with tempfile.TemporaryDirectory() as name:
                base=Path(name);root,logs,source,log,selection=self.capture_fixture(base)
                if arch=='x64':shutil.copy2(ROOT/'artifacts/runtime/native-zig/x64/registry_app.exe',root/'App/main.exe')
                if arch=='x64':
                    (root/'App/already-present.bin').write_bytes(source.read_bytes())
                    with (root/'ntbox.toml').open('a',encoding='utf-8') as stream:
                        stream.write('\n[[redirects]]\nsource = '+json.dumps(str(source))+'\ntarget = "App/already-present.bin"\n')
                config=(root/'ntbox.toml').read_bytes();original=source.read_bytes()
                inventory=base/'inventory.json'
                self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
                source.unlink();baseline=base/'baseline.json'
                self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture baseline','--output',baseline)
                source.write_bytes(original);working=base/'working.json'
                self.capture_invoke('environment-sample',root,'--inventory',inventory,'--label','fixture working','--output',working)
                selected=base/'Selection'
                result=self.capture_invoke('selection-from-diff',root,'--inventory',inventory,'--baseline',baseline,'--working',working,'--output',selected)
                self.assertEqual(result['result']['summary']['include'],1)
                archive=base/'Archive'
                self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selected/'selection.json','--output',archive)
                draft=base/'Draft'
                result=self.capture_invoke('profile-from-export',root,'--archive',archive,'--output',draft)
                self.assertFalse(result['result']['all_policy_automatic'])
                output=base/'Portable'
                self.capture_invoke('prepare',root,'--draft',draft/'ntbox.toml','--output',output)
                data=tomllib.loads((output/'ntbox.toml').read_text(encoding='utf-8'))
                route=next(r for r in data['redirects'] if r['source']==str(source))
                self.assertEqual((output/route['target']).read_bytes(),original)
                self.assertEqual((root/'ntbox.toml').read_bytes(),config);self.assertEqual(source.read_bytes(),original)
                self.assertEqual(self.invoke('check','--bundle',output)['status'],'completed')
                run=subprocess.run([str(output/'Start.exe'),'--registry-test'],capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(run.returncode,0,run.stderr)
                metadata=json.loads((draft/'draft.json').read_bytes())
                resources=metadata['prepared_resources']
                captured=draft/resources['files'][0]['path'] if resources['files'] else root/resources['expected_files'][0]['target']
                captured.write_bytes(b'tampered')
                rejected=base/'Rejected tampered draft'
                self.capture_invoke('prepare',root,'--draft',draft/'ntbox.toml','--output',rejected,code=1)
                self.assertFalse(rejected.exists())
                source.write_bytes(b'changed after sample')
                result=self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selected/'selection.json','--output',base/'Drifted export',code=1)
                self.assertEqual(result['error_code'],'partial_export')

    def test_saved_registry_projection_export_and_draft_audit_need_no_host_registration(self):
        from ntbox.registry_snapshot import capture
        import winreg
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,key=self.fixture(base);full='HKEY_CURRENT_USER\\'+key
            logs=base/'Logs';logs.mkdir();event=dict(version=1,event='registry',mode='capture',api='RegQueryValueExW',pid=2,key=full,value='',view=32,route='host',result=dict(domain='win32',success=True,code=0))
            (logs/'registry-2.jsonl').write_text(json.dumps(event)+'\n',encoding='utf-8')
            inventory=base/'inventory.json';self.capture_invoke('capture-inventory',root,'--logs',logs,'--output',inventory)
            scopes=[dict(hive='HKEY_CURRENT_USER',subkey=key,view=32)]
            saved={}
            for role,reader in (('before',lambda *a:([],[])),('after',lambda *a:([dict(path=full,values=[dict(name='',type=99,data_hex='00ff')])],[]))):
                path=base/(role+'-snapshot.json');path.write_text(json.dumps(capture(scopes,role,reader)),encoding='utf-8');saved[role]=path
                self.capture_invoke('environment-project',root,'--inventory',inventory,'--snapshot',path,'--output',base/(role+'.json'))
            selected=base/'Selection'
            self.capture_invoke('selection-from-diff',root,'--inventory',inventory,'--baseline',base/'before.json','--working',base/'after.json','--output',selected)
            archive=base/'Archive'
            self.capture_invoke('capture-export',root,'--inventory',inventory,'--selection',selected/'selection.json','--snapshot',saved['after'],'--output',archive)
            self.assertEqual(json.loads((archive/'manifest.json').read_bytes())['snapshot_time'],'saved-registry-snapshot-time')
            draft=base/'Draft'
            self.capture_invoke('profile-from-export',root,'--archive',archive,'--registry-working',saved['after'],'--output',draft)
            report=base/'audit.json'
            result=self.capture_invoke('audit-profile-draft',root,'--draft',draft/'ntbox.toml','--inventory',inventory,'--baseline',base/'before.json','--working',base/'after.json','--output',report)
            audit=json.loads(report.read_bytes());self.assertTrue(audit['native_plans_compiled']);self.assertFalse(audit['application_tested'])
            self.assertEqual(audit['semantic_registry_difference']['added_values'],1)
            self.assertEqual(audit['native']['base_values'],1)
            for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                with self.assertRaises(FileNotFoundError):winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|view)

    def test_cli_results_are_visible_in_real_studio_without_rerunning_operations(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base)
            self.invoke('check','--bundle',root,code=2)
            result=self.invoke('diagnostics','--bundle',root,'--output',base/'support.zip')
            output=base/'view.json'
            run=subprocess.run([str(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe'),'--tasks-ui-test',str(root/'ntbox.toml'),str(output)],timeout=20)
            self.assertEqual(run.returncode,0)
            view=json.loads(output.read_bytes());self.assertTrue(view['visible']);self.assertEqual(view['count'],2)
            self.assertEqual(view['task_id'],result['task_id']);self.assertIn('support.zip',view['detail'])
            self.assertEqual(len(self.invoke('tasks','--bundle',root)['tasks']),2)

    def test_package_command_and_mutable_tree_rejection(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base,'x64');output=base/'Package'
            backend=ROOT/'src/management/tools/operations_backend.py'
            self.invoke('package','--bundle',root,'--output',output,'--backend',backend)
            self.assertFalse((output/'NTBox Studio CLI.exe').exists())
            self.assertFalse((output/'NTBox Studio UI.exe').exists())
            self.assertEqual(self.invoke('check','--bundle',output,'--no-history')['status'],'completed')
            config=root/'ntbox.toml';config.write_text(config.read_text(encoding='utf-8').replace('payload = "App"','payload = "."'),encoding='utf-8')
            output=base/'Rejected'
            failed=self.invoke('package','--bundle',root,'--output',output,'--backend',backend,code=1)
            self.assertIn('separate from state',' '.join(failed['errors']));self.assertFalse(output.exists())

    def test_running_cli_operation_can_be_observed_before_completion(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root,_=self.fixture(base);backend=base/'controlled_backend.py';output=base/'Result'
            backend.write_text('''import json,sys,time
from pathlib import Path
output=Path(sys.argv[sys.argv.index('--output')+1]);output.mkdir()
(output.parent/'ready').write_text('ready')
deadline=time.monotonic()+15
while not (output.parent/'release').exists():
    if time.monotonic()>deadline:raise RuntimeError('Test backend timeout')
    time.sleep(.01)
print(json.dumps({'fixture':True}))
''',encoding='utf-8')
            process=subprocess.Popen([str(self.exe),'prepare-profile','--bundle',str(root),'--output',str(output),'--backend',str(backend)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            try:
                deadline=time.monotonic()+8
                while not (base/'ready').exists() and time.monotonic()<deadline:
                    self.assertIsNone(process.poll());time.sleep(.02)
                self.assertTrue((base/'ready').exists())
                tasks=self.invoke('tasks','--bundle',root)['tasks'];self.assertEqual(tasks[0]['status'],'running')
                view=base/'view.json';run=subprocess.run([str(ROOT/'artifacts/studio/previous-ui/NTBox Studio UI.exe'),'--tasks-ui-test',str(root/'ntbox.toml'),str(view)],timeout=10)
                self.assertEqual(run.returncode,0);data=json.loads(view.read_bytes())
                self.assertEqual(data['status'],'running');self.assertEqual(data['progress'],10)
            finally:
                (base/'release').write_text('finish')
                stdout,stderr=process.communicate(timeout=20)
            self.assertEqual(process.returncode,0,stdout+stderr)
            self.assertEqual(self.invoke('tasks','--bundle',root)['tasks'][0]['status'],'completed')

    def test_full_cli_profile_prepare_check_diagnostics_and_runtime_update(self):
        backend=ROOT/'src/management/tools/operations_backend.py'
        import winreg
        for arch in ('x86','x64'):
            with tempfile.TemporaryDirectory(prefix='NTBox CLI цикл ') as name:
                base=Path(name);source,key=self.fixture(base,arch);config=source/'ntbox.toml';before=config.read_bytes()
                state=source/'.ntbox/state';state.mkdir();(state/'user.bin').write_bytes(b'preserve source')
                draft=base/'Prepared profile'
                result=self.invoke('prepare-profile','--bundle',source,'--output',draft,'--backend',backend,'--arch',arch)
                self.assertFalse(result['result']['all_policy_automatic'])
                bundle=base/'Portable'
                result=self.invoke('prepare','--bundle',source,'--draft',draft/'ntbox.toml','--output',bundle,'--backend',backend)
                self.assertTrue(result['result']['fresh_state']);self.assertEqual(config.read_bytes(),before)
                self.assertEqual((state/'user.bin').read_bytes(),b'preserve source')
                self.assertFalse((bundle/'.ntbox/state/user.bin').exists())
                self.assertEqual(self.invoke('check','--bundle',bundle)['errors'],[])
                output=base/'Report.zip';result=self.invoke('diagnostics','--bundle',bundle,'--output',output,'--description','Проверка цикла')
                self.assertEqual(result['artifacts'],[str(output)])
                with zipfile.ZipFile(output) as archive:self.assertEqual(json.loads(archive.read('report.json'))['description'],'Проверка цикла')
                profile_before=(bundle/'ntbox.toml').read_bytes();plans_before=(bundle/'.ntbox/launch.bin').read_bytes()
                self.invoke('update','--bundle',bundle,'--source',ROOT,'--arch',arch)
                self.invoke('update','--bundle',bundle,'--source',ROOT,'--arch',arch,'--apply')
                self.assertEqual((bundle/'ntbox.toml').read_bytes(),profile_before);self.assertEqual((bundle/'.ntbox/launch.bin').read_bytes(),plans_before)
                run=subprocess.run([str(bundle/'Start.exe'),'--registry-test'],capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(run.returncode,0,run.stderr)
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError):winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|view)
                self.assertGreaterEqual(len(self.invoke('tasks','--bundle',bundle)['tasks']),4)
