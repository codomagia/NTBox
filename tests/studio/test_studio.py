import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import tomllib
import unittest
import zipfile
from unittest.mock import patch
from ntbox.bundle import initialize
from tools.studio_backend import read_draft,prepare

ROOT=Path(__file__).resolve().parents[2]


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


class StudioBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'Portable';(self.root/'App').mkdir(parents=True)
        (self.root/'App/main.exe').write_bytes(b'fixture')
        self.config=initialize(self.root,'App/main.exe','original')
        self.config.write_text(self.config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"'),encoding='utf-8')
        self.draft=self.root/'.ntbox/studio/drafts/test/ntbox.toml';self.draft.parent.mkdir(parents=True)
        self.draft.write_text(self.config.read_text(encoding='utf-8').replace('id = "original"','id = "edited"'),encoding='utf-8')
        self.report=dict(format='ntbox-studio-draft',version=1,source_config=str(self.config),source_sha256=digest(self.config),draft_sha256=digest(self.draft))
        self.metadata=self.draft.parent/'draft.json';self.metadata.write_text(json.dumps(self.report),encoding='utf-8')

    def test_draft_tamper_and_source_change_rejected_without_touching_active_config(self):
        original=self.config.read_bytes()
        self.draft.write_text('bad draft',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Draft hash'):read_draft(self.draft)
        self.assertEqual(self.config.read_bytes(),original)
        self.draft.write_bytes(original);self.report['draft_sha256']=digest(self.draft);self.metadata.write_text(json.dumps(self.report))
        self.config.write_text(self.config.read_text(encoding='utf-8')+'\n# external change\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Source configuration changed'):read_draft(self.draft)

    def test_shared_loader_validates_against_source_not_draft_directory(self):
        original=self.config.read_bytes();source,data,report,bundle=read_draft(self.draft)
        self.assertEqual(source,self.config);self.assertEqual(data['application']['id'],'edited')
        self.assertEqual(bundle['paths']['executable'],self.root/'App/main.exe')
        self.assertEqual(self.config.read_bytes(),original)
        self.assertEqual(list(self.root.glob('.studio-check-*')),[])

    def test_prepare_rejects_resource_tree_containing_live_state(self):
        self.draft.write_text(self.draft.read_text(encoding='utf-8').replace('payload = "App"','payload = "."'),encoding='utf-8')
        self.report['draft_sha256']=digest(self.draft);self.metadata.write_text(json.dumps(self.report))
        destination=self.root.parent/'Rejected copy'
        with self.assertRaisesRegex(ValueError,'separate from state'):prepare(self.draft,destination)
        self.assertFalse(destination.exists())

    def test_bridge_uses_new_copy_and_selected_resources_preserving_source_state(self):
        (self.root/'build-info.json').write_text('{"architecture":"x64"}')
        header=bytearray(70);header[:2]=b'MZ';struct.pack_into('<I',header,60,64);header[64:68]=b'PE\0\0';struct.pack_into('<H',header,68,0x14c)
        (self.root/'App/main.exe').write_bytes(header)
        state=self.root/'.ntbox/state/user-data.bin';state.parent.mkdir();state.write_bytes(b'preserve')
        def package(config,destination,**kwargs):
            self.assertEqual(kwargs['arch'],'x86')
            self.assertEqual(kwargs['configuration']['application']['id'],'edited')
            self.assertEqual(kwargs['resource_overrides']['snapshot'],self.root/'.ntbox/registry/base.reg')
            destination.mkdir();(destination/'.ntbox/reports').mkdir(parents=True)
            return dict(files=[])
        destination=self.root.parent/'New copy'
        with patch('tools.studio_backend.create',side_effect=package):result=prepare(self.draft,destination)
        self.assertTrue(result['fresh_state']);self.assertEqual(state.read_bytes(),b'preserve')
        self.assertEqual(tomllib.loads(self.config.read_text(encoding='utf-8'))['application']['id'],'original')


@unittest.skipUnless(os.name=='nt','WPF requires Windows')
class StudioExecutableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts.build_studio import build
        try:cls.exe=build()
        except ValueError as error:raise unittest.SkipTest(str(error))

    def invoke(self,*args):
        process=subprocess.Popen([str(self.exe),*map(str,args)])
        result=process.wait(timeout=35)
        if result:
            path=Path(tempfile.gettempdir())/('ntbox-studio-error-'+str(process.pid)+'.txt')
            self.fail('Studio exit '+str(result)+' '+(path.read_text(encoding='utf-8') if path.exists() else ''))

    def test_unsupported_and_duplicate_toml_is_rejected_without_silent_loss(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name)
            for text in ('version=1\nversion=2\n','[application]\nid="a"\n[application]\nid="b"\n','value={x=1}\n'):
                config=base/'invalid.toml';config.write_text(text,encoding='utf-8');output=base/'unexpected.toml'
                result=subprocess.run([str(self.exe),'--roundtrip',str(config),str(output)],timeout=15)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse(output.exists())

    def fixture(self,base):
        root=base/'Portable тест';(root/'App').mkdir(parents=True);(root/'App/main.exe').write_bytes(b'fixture')
        return initialize(root,'App/main.exe','fixture')

    def test_managed_fixture_roundtrip_without_external_app_dependency(self):
        configs=[ROOT/'tests/studio/fixtures/profiles/managed.toml']
        external=os.environ.get('NTBOX_STUDIO_PROFILE_FIXTURE')
        if external:configs.append(Path(external))
        with tempfile.TemporaryDirectory() as name:
            for i,config in enumerate(configs):
                out=Path(name)/(str(i)+'.toml');self.invoke('--roundtrip',config,out)
                self.assertEqual(tomllib.loads(out.read_text(encoding='utf-8')),tomllib.loads(config.read_text(encoding='utf-8')))

    def test_ui_controls_save_hash_bound_draft_and_keep_source_and_plans_unchanged(self):
        with tempfile.TemporaryDirectory(prefix='NTBox Studio тест ') as name:
            base=Path(name);config=self.fixture(base);before=config.read_bytes()
            plan=config.parent/'.ntbox/launch.bin';plan.write_bytes(b'preserve existing plan')
            out=base/'ui-result.json';self.invoke('--ui-test',config,out)
            report=json.loads(out.read_bytes());source,data,metadata,bundle=read_draft(Path(report['draft']))
            self.assertEqual(data['application']['id'],'Studio UI edited')
            self.assertEqual(data['application']['arguments'],['--проверка','value with spaces',''])
            self.assertEqual(data['redirects'][0]['target'],'.ntbox/state/ui')
            self.assertEqual(data['diagnostics']['file_trace_max_bytes'],24*1048576)
            self.assertIn('application.id',report['changes']);self.assertEqual(config.read_bytes(),before)
            self.assertEqual(plan.read_bytes(),b'preserve existing plan')

    def test_simple_navigation_hides_technical_controls_and_preserves_active_profile(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);config=self.fixture(base);before=config.read_bytes()
            output=base/'navigation.json';self.invoke('--simple-ui-test',config,output)
            report=json.loads(output.read_bytes())
            for field in ('home','advanced_hidden','help','advanced_available','returned_home'):
                self.assertTrue(report[field],field)
            self.assertIn('Start.exe',report['health'])
            self.assertIn('ntbox_runtime.dll',report['health'])
            self.assertEqual(config.read_bytes(),before)
            self.assertFalse((config.parent/'.ntbox/studio/drafts').exists())

    def test_support_archive_contains_description_and_bounded_logs_without_state_or_projects(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);config=self.fixture(base);root=config.parent
            logs=root/'.ntbox/logs';logs.mkdir();(logs/'latest.log').write_bytes(b'old\n'+b'x'*(5*1024*1024)+b'LATEST')
            for folder in ('Projects','.ntbox/state'):
                target=root/folder;target.mkdir(exist_ok=True);(target/'private.bin').write_bytes(b'project/state data')
            reports=root/'.ntbox/reports';reports.mkdir();(reports/'preparation.json').write_text('{"fixture":true}')
            before={p:p.read_bytes() for p in root.rglob('*') if p.is_file()}
            archive=base/'Отчёт.zip';self.invoke('--support-test',config,archive,'Ошибка при сохранении')
            with zipfile.ZipFile(archive) as z:
                summary=json.loads(z.read('report.json'));collection=json.loads(z.read('collection.json'))
                self.assertEqual(summary['description'],'Ошибка при сохранении');self.assertFalse(summary['application_tested'])
                self.assertEqual(z.read('ntbox.toml'),before[config])
                log=z.read('logs/latest.log');self.assertEqual(len(log),4*1024*1024);self.assertTrue(log.endswith(b'LATEST'))
                self.assertIn('reports/preparation.json',z.namelist())
                self.assertFalse(any('private.bin' in path or path.endswith('.reg') for path in z.namelist()))
                record=next(f for f in collection['files'] if f['path']=='logs/latest.log')
                self.assertTrue(record['truncated']);self.assertGreater(record['offset'],0)
            for p,data in before.items():self.assertEqual(p.read_bytes(),data)
            previous=archive.read_bytes();result=subprocess.run([str(self.exe),'--support-test',str(config),str(archive)],timeout=15)
            self.assertNotEqual(result.returncode,0);self.assertEqual(archive.read_bytes(),previous)
            self.assertEqual(list(base.glob('.ntbox-report-*.tmp')),[])

    def test_support_archive_enforces_total_size_limit(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);config=self.fixture(base);logs=config.parent/'.ntbox/logs';logs.mkdir()
            for i in range(10):(logs/(str(i)+'.log')).write_bytes(b'a'*(4*1024*1024))
            archive=base/'bounded.zip';self.invoke('--support-test',config,archive)
            with zipfile.ZipFile(archive) as z:
                collection=json.loads(z.read('collection.json'))
                self.assertEqual(sum(f['included_bytes'] for f in collection['files']),32*1024*1024)
                self.assertTrue(collection['omitted'])
                self.assertTrue(any(f['truncated'] for f in collection['files']))

    def test_preparation_request_is_explicitly_unfinished_and_does_not_touch_program(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);program=base/'Программа.exe';program.write_bytes(b'not executed')
            output=base/'preparation.json';self.invoke('--preparation-test',program,output)
            report=json.loads(output.read_bytes());self.assertEqual(report['status'],'not_prepared')
            self.assertFalse(report['portable_created']);self.assertFalse(report['resources_collected'])
            self.assertEqual(Path(report['program']),program);self.assertEqual(program.read_bytes(),b'not executed')
            before=output.read_bytes();result=subprocess.run([str(self.exe),'--preparation-test',str(program),str(output)],timeout=15)
            self.assertNotEqual(result.returncode,0);self.assertEqual(output.read_bytes(),before)

    def test_capture_validation_does_not_require_virtual_registry_inputs(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);root=base/'Capture';(root/'App').mkdir(parents=True)
            (root/'App/main.exe').write_bytes(b'fixture')
            config=initialize(root,'App/main.exe','capture fixture',mode='capture')
            (root/'.ntbox/registry/base.reg').unlink();(root/'.ntbox/registry/paths.json').unlink()
            output=base/'inspection.json';self.invoke('--inspect',config,output)
            self.assertEqual(json.loads(output.read_bytes())['errors'],[])

    def test_launch_hash_status_detects_stale_plans(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name);config=self.fixture(base);plan=config.parent/'.ntbox/launch.bin'
            plan.write_bytes(b'NBL1'+struct.pack('<I',3)+hashlib.sha256(config.read_bytes()).digest())
            (config.parent/'.ntbox/processes.bin').write_bytes(b'NBP1'+struct.pack('<II',1,0)+hashlib.sha256(config.read_bytes()).digest())
            import zlib
            (config.parent/'.ntbox/credentials.bin').write_bytes(b'NBK1'+struct.pack('<II',0,zlib.crc32(bytes(4)))+hashlib.sha256(config.read_bytes()).digest())
            out=base/'inspection.json';self.invoke('--inspect',config,out)
            self.assertTrue(json.loads(out.read_bytes())['plans_match'])
            credential_plan=config.parent/'.ntbox/credentials.bin'
            valid=credential_plan.read_bytes()
            credential_plan.write_bytes(valid[:8]+bytes([valid[8]^1])+valid[9:])
            self.invoke('--inspect',config,out)
            self.assertFalse(json.loads(out.read_bytes())['plans_match'])
            credential_plan.write_bytes(valid)
            config.write_bytes(config.read_bytes()+b'\n# changed\n');self.invoke('--inspect',config,out)
            self.assertFalse(json.loads(out.read_bytes())['plans_match'])

    def test_studio_draft_prepares_and_runs_real_native_fixture_with_fresh_state(self):
        import shutil
        import uuid
        import winreg
        for arch in ('x86','x64'):
            native=ROOT/'artifacts/runtime/native-zig'/arch/'registry_app.exe'
            if not native.exists():self.skipTest('Build native fixtures first')
            with tempfile.TemporaryDirectory(prefix='Studio build тест ') as name:
                base=Path(name);config=self.fixture(base);shutil.copy2(native,config.parent/'App/main.exe')
                key='Software\\NTBoxStudio_'+uuid.uuid4().hex
                text=config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"')
                text=text.replace('arguments = []','arguments = '+json.dumps([key]))
                text=text.replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\'+key]))
                config.write_text(text,encoding='utf-8');before=config.read_bytes()
                state=config.parent/'.ntbox/state/preserve.bin';state.parent.mkdir();state.write_bytes(b'user state')
                out=base/'draft-path.txt';self.invoke('--draft-test',config,out)
                destination=base/'Prepared copy';report=prepare(Path(out.read_text(encoding='utf-8')),destination)
                self.assertTrue(report['fresh_state']);self.assertFalse((destination/'.ntbox/state/preserve.bin').exists())
                self.assertEqual(state.read_bytes(),b'user state');self.assertEqual(config.read_bytes(),before)
                run=subprocess.run([str(destination/'Start.exe'),'--registry-test'],capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(run.returncode,0,run.stderr)
                for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                    with self.assertRaises(FileNotFoundError):winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|view)
