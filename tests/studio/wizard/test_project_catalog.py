"""Exercise the same compiled catalog used by WPF, without touching host applications."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import uuid
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/management'))
from ntbox.project_identity import new_record, write_new

CLI = ROOT / 'artifacts/cli/NTBox Projects CLI.exe'
GUI = ROOT / 'artifacts/studio/wizard/NTBox Studio exp 2.0.0.exe'


class ProjectCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt' or not CLI.is_file():
            raise unittest.SkipTest('Build Studio project experiment first on Windows')

    def setUp(self):
        parent = CLI.parent / 'tests'
        parent.mkdir(exist_ok=True)
        self.tempdir = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.lab, self.portables = self.root / 'Lab', self.root / 'Portables'
        self.clean_env = {k: v for k, v in os.environ.items() if not k.startswith('NTBOX_')}

    def call(self, *args, ok=True):
        result = subprocess.run([str(CLI), *map(str, args), '--workspace', str(self.root)],
                                capture_output=True, timeout=20, env=self.clean_env)
        value = json.loads(result.stdout.decode('utf-8-sig'))
        self.assertEqual(result.returncode, 0 if ok else 1, value)
        return value

    def create(self, name='Тестовая программа'):
        path = Path(self.call('create', '--name', name)['path'])
        return path, json.loads((path / 'project.json').read_text(encoding='utf-8'))['project_id']

    def test_persistent_workspace_roots_and_explicit_overrides(self):
        file=self.root/'.studio/settings.json'
        self.assertFalse(file.exists())
        lab,ports=self.root/'Other Lab',self.root/'Other Portables'
        self.call('settings-save','--lab',lab,'--portables',ports)
        for command in ('settings-show','list'):
            state=self.call(command)
            self.assertEqual(Path(state['lab' if command=='settings-show' else 'lab_root']),lab)
            self.assertEqual(Path(state['portables' if command=='settings-show' else 'portables_root']),ports)
        before=file.read_bytes()
        override=self.call('list','--lab',self.lab,'--portables',self.portables)
        self.assertEqual(Path(override['lab_root']),self.lab)
        self.assertEqual(file.read_bytes(),before)
        self.assertFalse(lab.exists());self.assertFalse(ports.exists())
        project,_=self.create();self.assertEqual(project.parent,lab)

    def test_invalid_workspace_roots_preserve_saved_settings(self):
        self.call('settings-save','--lab',self.lab,'--portables',self.portables)
        file=self.root/'.studio/settings.json';before=file.read_bytes()
        existing=self.root/'file.txt';existing.write_text('keep')
        for lab,ports in [(self.lab,self.lab),(self.lab,self.lab/'Nested'),('relative',self.portables),('C:relative',self.portables),(existing,self.portables)]:
            self.call('settings-save','--lab',lab,'--portables',ports,ok=False)
            self.assertEqual(file.read_bytes(),before)

    def test_settings_format_rejects_missing_fields_and_future_versions(self):
        file=self.root/'.studio/settings.json';file.parent.mkdir()
        for record in [dict(lab=str(self.lab),portables=str(self.portables)),dict(format='ntbox-studio-settings',version=2,lab=str(self.lab),portables=str(self.portables))]:
            file.write_text(json.dumps(record));before=file.read_bytes()
            self.call('list',ok=False);self.assertEqual(file.read_bytes(),before)
        self.call('settings-save','--lab',self.lab,'--portables',self.portables)
        self.assertEqual(self.call('list')['projects'],[])

    def bundle(self, name='Портативка с пробелами', external=False, project_id=None):
        path = (self.root / 'External' if external else self.portables) / name
        (path / '.ntbox').mkdir(parents=True)
        (path / 'ntbox.toml').write_text('[application]\nid="synthetic fixture"', encoding='utf-8')
        (path / 'user-state.bin').write_bytes(b'USER_DATA_DO_NOT_REPLACE')
        if project_id is not None:
            write_new(path / '.ntbox/project.json', new_record(name, project_id=project_id, portable=True), portable=True)
        return path

    def test_current_catalog_rejects_missing_identity_without_adoption(self):
        self.assertEqual(self.call('list')['projects'], [])
        self.assertFalse(self.lab.exists())
        old = self.lab / 'Existing material'
        (old / 'runs').mkdir(parents=True)
        (old / 'runs/evidence.json').write_bytes(b'{"preserve":true}')
        state = self.call('list')
        self.assertEqual(state['projects'], [])
        self.assertTrue(state['issues'])
        self.assertNotIn('unidentified', state)
        self.call('adopt-lab', '--path', old, '--name', 'Old material', ok=False)
        self.assertFalse((old / 'project.json').exists())
        self.assertEqual((old / 'runs/evidence.json').read_bytes(), b'{"preserve":true}')

    def test_from_external_portable_uses_its_id_and_reopens_without_overwrite(self):
        _, unrelated = self.create('Unrelated empty project')
        pid=str(uuid.uuid4());bundle=self.bundle(external=True,project_id=pid)
        before={str(p.relative_to(bundle)):p.read_bytes() for p in bundle.rglob('*') if p.is_file()}
        added=self.call('from-portable','--path',bundle);project=Path(added['path'])
        self.assertEqual(added['project_id'],pid)
        self.assertEqual(json.loads((project/'project.json').read_text())['project_id'],pid)
        marker=project/'profile/working-notes.txt';marker.write_bytes(b'KEEP EXISTING SOURCES')
        self.assertEqual(self.call('from-portable','--path',bundle),added)
        self.assertEqual(marker.read_bytes(),b'KEEP EXISTING SOURCES')
        state=self.call('list');self.assertEqual(len(state['projects']),2)
        linked=next(p for p in state['projects'] if p['project_id']==pid)
        self.assertEqual(len(linked['lab_paths']),1);self.assertIsNotNone(linked['portable'])
        self.assertNotEqual(pid,unrelated)
        self.assertEqual(before,{str(p.relative_to(bundle)):p.read_bytes() for p in bundle.rglob('*') if p.is_file()})

    def test_from_standard_or_nested_portable_remains_discoverable(self):
        for name in ('Direct','Group/Nested'):
            pid=str(uuid.uuid4());bundle=self.bundle(name=name,project_id=pid)
            self.call('from-portable','--path',bundle)
            project=next(p for p in self.call('list')['projects'] if p['project_id']==pid)
            self.assertEqual(len(project['lab_paths']),1);self.assertIsNotNone(project['portable'])

    def test_from_portable_rejects_missing_id_corrupt_index_and_duplicate_lab(self):
        bad=self.bundle(external=True)
        self.call('from-portable','--path',bad,ok=False)
        self.assertEqual(self.call('list')['projects'],[])
        pid=str(uuid.uuid4());good=self.bundle(name='Valid',external=True,project_id=pid)
        index=self.lab/'.studio/connections.json';index.write_text('{}')
        self.call('from-portable','--path',good,ok=False)
        self.assertEqual(list(self.lab.glob('*/project.json')),[])
        index.write_text(json.dumps({'format':'ntbox-project-connections','version':2,'portables':[]}))
        project=Path(self.call('from-portable','--path',good)['path']);shutil.copytree(project,self.lab/'Duplicate')
        self.call('from-portable','--path',good,ok=False)

    def test_from_portable_failed_connection_save_removes_only_new_project(self):
        import ctypes
        from ctypes import wintypes as w
        pid=str(uuid.uuid4());bundle=self.bundle(external=True,project_id=pid)
        self.lab.mkdir(exist_ok=True);(self.lab/'.studio').mkdir(exist_ok=True)
        index=self.lab/'.studio/connections.json';original=json.dumps({'format':'ntbox-project-connections','version':2,'portables':[]});index.write_text(original)
        k=ctypes.WinDLL('kernel32',use_last_error=True);k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE];k.CreateFileW.restype=w.HANDLE;k.CloseHandle.argtypes=[w.HANDLE]
        handle=k.CreateFileW(str(index),0x80000000,1,None,3,0x80,None)
        self.assertNotEqual(handle,w.HANDLE(-1).value)
        try:self.call('from-portable','--path',bundle,ok=False)
        finally:k.CloseHandle(handle)
        self.assertEqual(index.read_text(),original)
        self.assertEqual(list(self.lab.glob('*/project.json')),[])
        self.assertEqual(list(self.lab.glob('.project-import-*')),[])
        self.assertEqual(json.loads((bundle/'.ntbox/project.json').read_text())['project_id'],pid)

    def test_external_connection_id_match_and_reopen(self):
        project, pid = self.create()
        bundle = self.bundle(external=True, project_id=pid)
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.iterdir() if p.is_file()}
        self.call('connect', '--project-id', pid, '--path', bundle)
        item = self.call('list')['projects'][0]
        self.assertEqual(item['project_id'], pid)
        self.assertEqual(Path(item['portable']['path']),bundle)
        self.assertTrue(item['portable']['external'])
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.iterdir() if p.is_file()})
        self.assertTrue((project / 'profile').is_dir())
        self.assertFalse((project / 'profile/ntbox.toml').exists())

    def test_standard_portable_survives_lab_removal_and_restores_same_id(self):
        project, pid = self.create()
        bundle = self.bundle(project_id=pid)
        self.call('connect', '--project-id', pid, '--path', bundle)
        self.assertEqual(len(json.loads((self.lab / '.studio/connections.json').read_text())['portables']),1)
        shutil.rmtree(project)  # Exact disposable fixture folder, never a live project.
        item = self.call('list')['projects'][0]
        self.assertEqual(item['project_id'], pid)
        self.assertEqual(item['lab_paths'], [])
        self.assertEqual(item['status'], 'Без материалов Lab')
        restored = Path(self.call('restore', '--project-id', pid)['path'])
        self.assertEqual(json.loads((restored / 'project.json').read_text())['project_id'], pid)
        self.assertEqual(list((restored / 'analysis').iterdir()), [])

    def test_reconnect_replaces_one_binding_and_preserves_old_folder(self):
        project, pid = self.create()
        bundle = self.bundle(project_id=pid)
        self.call('connect', '--project-id', pid, '--path', bundle)
        project.rename(self.lab / 'Имя меняется')
        bundle.rename(self.portables / 'Тоже другое имя')
        new = self.bundle('Вторая сборка', project_id=pid)
        self.call('connect', '--project-id', pid, '--path', new)
        item = self.call('list')['projects'][0]
        self.assertEqual(item['project_id'], pid)
        self.assertEqual(Path(item['portable']['path']),new)
        self.assertTrue((self.portables/'Тоже другое имя/user-state.bin').is_file())
        self.assertEqual(len(json.loads((self.lab/'.studio/connections.json').read_text())['portables']),1)

    def test_wrong_id_and_duplicate_lab_cannot_be_silently_rebound(self):
        first, a = self.create('First')
        _, b = self.create('Second')
        bundle = self.bundle(project_id=a)
        self.call('connect', '--project-id', a, '--path', bundle)
        identity = (bundle / '.ntbox/project.json').read_bytes()
        self.call('connect', '--project-id', b, '--path', bundle, ok=False)
        self.assertEqual((bundle / '.ntbox/project.json').read_bytes(), identity)
        shutil.copytree(first, self.lab / 'Duplicate')
        state = self.call('list')
        self.assertTrue(next(x for x in state['projects'] if x['project_id'] == a)['conflict'])
        self.call('connect', '--project-id', a, '--path', bundle, ok=False)

    def test_corruption_future_schema_and_missing_external_are_visible(self):
        _, pid = self.create()
        bundle = self.bundle(external=True, project_id=pid)
        self.call('connect', '--project-id', pid, '--path', bundle)
        moved = bundle.with_name('Moved')
        bundle.rename(moved)
        state = self.call('list')
        self.assertFalse(state['projects'][0]['portable']['available'])
        self.call('connect', '--project-id', pid, '--path', moved)
        record = json.loads((moved / '.ntbox/project.json').read_text())
        record['version'] = 999
        (moved / '.ntbox/project.json').write_text(json.dumps(record))
        self.assertTrue(any('формат' in x for x in self.call('list')['issues']))
        (self.lab / '.studio/connections.json').write_text('{BROKEN')
        self.assertTrue(self.call('list')['issues'])

    def test_scan_does_not_recurse_payload_or_create_new_roots(self):
        b = self.bundle()
        nested = b / 'App/deep/.ntbox'
        nested.mkdir(parents=True)
        (nested / 'project.json').write_text('{BROKEN')
        result = self.call('list')
        self.assertEqual(len(result['issues']), 1)
        self.assertFalse(self.lab.exists())

    def test_invalid_names_and_nested_roots_are_rejected(self):
        self.call('create', '--name', '  ', ok=False)
        result = subprocess.run([str(CLI), 'list', '--lab', str(self.root), '--portables', str(self.root / 'nested')], capture_output=True, env=self.clean_env, timeout=20)
        self.assertNotEqual(result.returncode, 0)

    def test_copy_of_build_is_grouped_but_external_identity_change_is_not(self):
        _, pid = self.create()
        bundle = self.bundle(project_id=pid)
        self.call('connect', '--project-id', pid, '--path', bundle)
        shutil.copytree(bundle, self.portables / 'Копия сборки')
        item = self.call('list')['projects'][0]
        self.assertEqual(Path(item['portable']['path']),bundle)
        self.assertFalse(item['conflict'])
        self.assertFalse(item['connection_required'])
        other = self.bundle(external=True, project_id=pid)
        self.call('connect', '--project-id', pid, '--path', other)
        record = json.loads((other / '.ntbox/project.json').read_text())
        record['project_id'] = str(uuid.uuid4())
        (other / '.ntbox/project.json').write_text(json.dumps(record))
        state = self.call('list')
        self.assertEqual(len(state['projects']), 1)
        self.assertFalse(state['projects'][0]['portable']['available'])
        self.assertEqual(Path(state['projects'][0]['portable']['path']),other)
        self.assertTrue(any('ID' in x for x in state['issues']))

    def test_multiple_unselected_copies_require_explicit_connection(self):
        _,pid=self.create();first=self.bundle(project_id=pid);second=self.bundle('Copy',project_id=pid)
        item=self.call('list')['projects'][0]
        self.assertIsNone(item['portable']);self.assertTrue(item['connection_required'])
        self.call('connect','--project-id',pid,'--path',second)
        item=self.call('list')['projects'][0];self.assertEqual(Path(item['portable']['path']),second)
        self.assertFalse(item['connection_required']);self.assertTrue(first.exists())

    def test_connection_schema_and_duplicate_project_rows_are_rejected(self):
        _,pid=self.create();a=self.bundle(project_id=pid);b=self.bundle('Copy',project_id=pid)
        index=self.lab/'.studio/connections.json'
        for data in [dict(format='ntbox-project-connections',version=1,bundles=[]),
                     dict(format='ntbox-project-connections',version=2,portables=[dict(project_id=pid,path=str(a)),dict(project_id=pid,path=str(b))])]:
            index.write_text(json.dumps(data));before=index.read_bytes()
            self.call('connect','--project-id',pid,'--path',a,ok=False)
            self.assertEqual(index.read_bytes(),before);self.assertTrue(self.call('list')['issues'])

    def test_materials_copy_preserves_bytes_and_provenance_without_portable(self):
        project,pid=self.create();source=self.root/'trace with spaces.txt'
        source.write_bytes('Трасса вне портативки'.encode('utf-16'));before=source.read_bytes()
        self.assertEqual(self.call('materials-list','--project-id',pid)['files'],[])
        result=self.call('materials-add','--project-id',pid,'--input',source)
        self.assertEqual(result['sha256'],hashlib.sha256(before).hexdigest())
        self.assertEqual(result['project_id'],pid)
        target=project/result['path'];self.assertEqual(target.read_bytes(),before)
        self.assertEqual(Path(result['source']),source)
        origin=json.loads((target.parent/'.ntbox-origin.json').read_text(encoding='utf-8'))
        self.assertEqual(origin,result);self.assertEqual(source.read_bytes(),before)
        (project/'profile/private.txt').write_bytes(b'WORKING SETTINGS')
        listed=self.call('materials-list','--project-id',pid)
        self.assertEqual({r['path'] for r in listed['files']},{result['path'],str(target.parent.relative_to(project)).replace(chr(92),'/')+'/.ntbox-origin.json'})
        preview=self.call('materials-read','--project-id',pid,'--file',result['path'])
        self.assertEqual(preview['Text'],'Трасса вне портативки')
        second=self.call('materials-add','--project-id',pid,'--input',source)
        self.assertNotEqual(result['path'],second['path']);self.assertEqual(target.read_bytes(),before)
        self.assertEqual(self.call('list')['projects'][0]['portable'],None)

    def test_materials_reject_escape_working_profile_and_reserved_name(self):
        project,pid=self.create();(project/'captures').mkdir(exist_ok=True)
        for path in ['profile/private.txt','captures/../../project.json','../outside.txt']:
            self.call('materials-read','--project-id',pid,'--file',path,ok=False)
        reserved=self.root/'.ntbox-origin.json';reserved.write_bytes(b'KEEP')
        self.call('materials-add','--project-id',pid,'--input',reserved,ok=False)
        self.assertEqual(reserved.read_bytes(),b'KEEP')
        self.assertEqual(self.call('materials-list','--project-id',pid)['files'],[])

    def test_corrupt_connection_index_preserves_identity(self):
        _, pid = self.create()
        bundle = self.bundle(external=True, project_id=pid)
        before = (bundle / '.ntbox/project.json').read_bytes()
        (self.lab / '.studio/connections.json').write_text('{}')
        self.call('connect', '--project-id', pid, '--path', bundle, ok=False)
        self.assertEqual((bundle / '.ntbox/project.json').read_bytes(), before)

    def test_junction_metadata_is_not_followed(self):
        _, pid = self.create()
        target = self.root / 'Outside'
        target.mkdir()
        junction = self.portables / 'Linked application'
        self.portables.mkdir(exist_ok=True)
        # Native PowerShell creates a directory junction without elevation.
        script = self.root / 'junction.ps1'
        script.write_text('param($linkPath,$targetPath)\n$ErrorActionPreference="Stop"\nNew-Item -ItemType Junction -Path $linkPath -Target $targetPath | Out-Null', encoding='utf-8-sig')
        result = subprocess.run([shutil.which('pwsh') or 'powershell', '-NoProfile', '-File', str(script),
                                 str(junction), str(target)], capture_output=True, timeout=20)
        if result.returncode:
            self.skipTest('Junction creation unavailable: ' + result.stderr.decode('utf-8', errors='replace')[:300])
        self.addCleanup(lambda: junction.rmdir() if junction.exists() else None)
        state = self.call('list')
        self.assertTrue(state['issues'])
        self.assertEqual(len(state['projects']), 1)
        self.assertEqual(state['projects'][0]['project_id'], pid)

    def test_gui_renders_from_same_catalog_without_mutation(self):
        if not GUI.is_file():
            self.skipTest('Build WPF experiment')
        _, pid = self.create()
        b = self.bundle(project_id=pid)
        self.call('connect', '--project-id', pid, '--path', b)
        before = {str(p): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        screenshot = self.root / 'window.png'
        result = subprocess.run([str(GUI), '--workspace', str(self.root), '--render', str(screenshot)], capture_output=True, timeout=30, env=self.clean_env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(screenshot.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
        self.assertGreater(screenshot.stat().st_size, 10000)
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.root.rglob('*') if p.is_file() and p != screenshot})


if __name__ == '__main__':
    unittest.main(verbosity=2)
