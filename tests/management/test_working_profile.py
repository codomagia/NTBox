import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.project_identity import new_record,write_new,read
from ntbox.state_rebase import decode,encode,rebase
from ntbox.working_profile import import_profile,status,read_file,save_file,save_settings,preview,apply,recover,sha,guard
from tools.package_lifecycle import package

ROOT=Path(__file__).resolve().parents[2]


class StateRebaseTests(unittest.TestCase):
    def test_three_way_values_keys_bindings_and_deletions(self):
        key=(64,'hkey_current_user\\test');child=(64,key[1]+'\\child')
        keys={key:'HKEY_CURRENT_USER\\Test',child:'HKEY_CURRENT_USER\\Test\\Child'}
        old={(key,'changed'):(keys[key],'changed',1,3,b'base'),(key,'removed'):(keys[key],'removed',1,3,b'old'),(key,'default'):(keys[key],'default',1,3,b'old default')}
        def binding(relative):
            parts=[(s+'\0').encode('utf-16-le') for s in (relative,'prefix','suffix')]
            return struct.pack('<3I',*(len(p)//2 for p in parts))+b''.join(parts)
        old[(key,'binding')]=(keys[key],'binding',2,1,binding('App/old'))
        base=encode(bytes(32),keys,old)
        current=dict(old);current[(key,'changed')]=(*old[(key,'changed')][:4],b'user');current.pop((key,'removed'))
        state=encode(bytes(32),{key:keys[key]},current)
        proposed=dict(old);proposed[(key,'default')]=(*old[(key,'default')][:4],b'new default');proposed[(key,'new')]=(keys[key],'new',1,3,b'added')
        proposed[(key,'binding')]=(keys[key],'binding',2,1,binding('App/new'))
        result,note=rebase(base,state,encode(bytes([1])*32,keys,proposed))
        identity,k,v=decode(result)
        self.assertEqual(identity,bytes([1])*32);self.assertNotIn(child,k)
        self.assertEqual(v[(key,'changed')][-1],b'user');self.assertEqual(v[(key,'default')][-1],b'new default')
        self.assertNotIn((key,'removed'),v);self.assertEqual(v[(key,'new')][-1],b'added')
        self.assertEqual(v[(key,'binding')][-1],binding('App/new'))

    def test_corruption_and_foreign_checkpoint_rejected(self):
        base=encode(bytes(32),{},{});bad=bytearray(base);bad[40]^=1
        with self.assertRaises(ValueError):rebase(base,bytes(bad),base)
        with self.assertRaises(ValueError):rebase(base,encode(bytes([1])*32,{},{}),base)


@unittest.skipUnless(os.name=='nt','Native profile publication on Windows')
class WorkingProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.bundle=self.root/'Portable';(self.bundle/'App').mkdir(parents=True)
        binary=ROOT/'artifacts/runtime/native-zig/x64/lifecycle_app.exe'
        if not binary.is_file():self.skipTest('Build native fixtures')
        shutil.copy2(binary,self.bundle/'App/main.exe')
        self.config=initialize(self.bundle,'App/main.exe','Profile fixture')
        self.config.write_text(self.config.read_text().replace('payload = "."','payload = "App"').replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\Lifecycle','HKEY_CURRENT_USER\\User-Marker'])),encoding='utf-8')
        package(self.config,'x64')
        self.project=self.root/'Lab/project';self.project.mkdir(parents=True)
        pid=read(self.bundle/'.ntbox/project.json',portable=True)['project_id']
        write_new(self.project/'project.json',new_record('Fixture',project_id=pid),portable=False)
        self.state=self.bundle/'.ntbox/state/registry-test.bin'
        self.state.parent.mkdir(parents=True)
        self.marker=self.state.parent/'browser/user-data';self.marker.parent.mkdir();self.marker.write_bytes(b'KEEP USER DATA')

    def files(self):return {p.relative_to(self.bundle).as_posix():sha(p) for p in self.bundle.rglob('*') if p.is_file()}

    def test_published_paths_do_not_follow_working_edits_or_invalid_toml(self):
        published=status(self.project,self.bundle)['published']
        import_profile(self.project,self.bundle)
        source=self.project/'profile/ntbox.toml'
        raw=source.read_text(encoding='utf-8')
        source.write_text(raw.replace('logs = ".ntbox/logs"','logs = ".ntbox/working-logs"'),encoding='utf-8')
        info=status(self.project,self.bundle)
        self.assertEqual(info['storage']['logs'],'.ntbox/working-logs')
        self.assertEqual(info['published'],published)
        source.write_text('invalid = [',encoding='utf-8')
        broken=status(self.project,self.bundle)
        self.assertTrue(broken['validation_error']);self.assertEqual(broken['published'],published)

    def edit(self):
        info=read_file(self.project,self.bundle,'ntbox.toml')
        return save_file(self.project,self.bundle,'ntbox.toml',info['text'].replace('arguments = []','arguments = ["edited argument"]'),info['revision'])

    def test_import_only_source_inputs_and_concurrent_edit_guard(self):
        before=self.files();info=import_profile(self.project,self.bundle)
        self.assertTrue(info['imported']);self.assertEqual(before,self.files())
        self.assertEqual(set(p.relative_to(self.project/'profile').as_posix() for p in (self.project/'profile').rglob('*') if p.is_file()),{'ntbox.toml','.ntbox/registry/base.reg','.ntbox/registry/paths.json','working.json'})
        saved=self.edit();self.assertNotEqual(saved['revision'],info['revision'])
        with self.assertRaises(ValueError):save_file(self.project,self.bundle,'ntbox.toml',info['text'],info['revision'])
        with self.assertRaises(ValueError):save_file(self.project,self.bundle,'ntbox.toml','broken',saved['revision'])
        self.assertEqual(before,self.files())

    def test_preview_and_apply_rebase_checkpoint_preserve_user_files_and_native_load(self):
        base=(self.bundle/'.ntbox/base.bin').read_bytes();profile,keys,values=decode(base)
        key=(64,'hkey_current_user\\user-marker');keys[key]='HKEY_CURRENT_USER\\User-Marker'
        values[(key,'value')]=(keys[key],'value',1,3,b'PRESERVED')
        self.state.write_bytes(encode(profile,keys,values));old_build=read(self.bundle/'.ntbox/project.json',portable=True)['build_id']
        import_profile(self.project,self.bundle);self.edit();before=self.files()
        plan=preview(self.project,self.bundle);self.assertEqual(before,self.files());self.assertIsNotNone(plan['state_rebase'])
        result=apply(self.project,self.bundle,plan['preview_id']);self.assertTrue(result['success'])
        self.assertEqual(self.marker.read_bytes(),b'KEEP USER DATA');self.assertEqual(decode(self.state.read_bytes())[2][(key,'value')][-1],b'PRESERVED')
        self.assertNotEqual(read(self.bundle/'.ntbox/project.json',portable=True)['build_id'],old_build)
        self.assertFalse(status(self.project,self.bundle)['drift'])
        run=subprocess.run([str(self.bundle/'Start.exe'),'--registry-test'],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(run.returncode,23,run.stdout+run.stderr)
        self.assertEqual(decode(self.state.read_bytes())[2][(key,'value')][-1],b'PRESERVED')

    def test_target_drift_and_stale_preview_rejected(self):
        import_profile(self.project,self.bundle);self.edit();plan=preview(self.project,self.bundle)
        self.state.write_bytes((self.bundle/'.ntbox/base.bin').read_bytes())
        before=self.files()
        with self.assertRaises(ValueError):apply(self.project,self.bundle,plan['preview_id'])
        self.assertEqual(before,self.files())
        self.config.write_text(self.config.read_text()+'\n# external edit\n')
        with self.assertRaises(ValueError):preview(self.project,self.bundle)

    def test_busy_broker_and_unsafe_state_move_rejected(self):
        import_profile(self.project,self.bundle);self.edit()
        with guard(Path(str(self.state)+'.lock')):
            with self.assertRaises(OSError):preview(self.project,self.bundle)
        info=read_file(self.project,self.bundle,'ntbox.toml')
        save_file(self.project,self.bundle,'ntbox.toml',info['text'].replace('state = ".ntbox/state"','state = ".ntbox/elsewhere"'),info['revision'])
        with self.assertRaisesRegex(ValueError,'payload/state'):preview(self.project,self.bundle)
        self.assertEqual(self.marker.read_bytes(),b'KEEP USER DATA')

    def test_ordinary_write_failure_rolls_back_all_target_bytes(self):
        import_profile(self.project,self.bundle);self.edit();plan=preview(self.project,self.bundle);before=self.files()
        from ntbox import working_profile as api
        original=api.atomic;calls=[0]
        def fail_once(path,raw):
            calls[0]+=1
            if calls[0]==3:raise OSError('simulated write failure')
            return original(path,raw)
        with patch.object(api,'atomic',side_effect=fail_once):
            with self.assertRaisesRegex(OSError,'simulated'):apply(self.project,self.bundle,plan['preview_id'])
        after=self.files();after.pop('.ntbox/state/registry-test.bin.lock',None)
        self.assertEqual(before,after);self.assertFalse(status(self.project,self.bundle)['drift'])

    def test_reimport_requires_revision_and_keeps_old_working_sources(self):
        initial=import_profile(self.project,self.bundle);saved=self.edit()
        with self.assertRaises(ValueError):import_profile(self.project,self.bundle)
        import_profile(self.project,self.bundle,expected_revision=saved['revision'])
        self.assertTrue(list((self.project/'backups').glob('import-*/ntbox.toml')))

    def test_interrupted_apply_requires_and_supports_explicit_recovery(self):
        import_profile(self.project,self.bundle);self.edit();plan=preview(self.project,self.bundle);before=self.files()
        from ntbox import working_profile as api
        original=api.atomic;calls=[0]
        def interrupt(path,raw):
            calls[0]+=1
            if calls[0]==3:raise KeyboardInterrupt('simulated process interruption')
            return original(path,raw)
        with patch.object(api,'atomic',side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):apply(self.project,self.bundle,plan['preview_id'])
        self.assertEqual(status(self.project,self.bundle)['recovery'],[plan['preview_id']])
        with self.assertRaises(ValueError):preview(self.project,self.bundle)
        result=recover(self.project,self.bundle,plan['preview_id']);self.assertTrue(result['success'])
        self.assertEqual(before,self.files());self.assertFalse(status(self.project,self.bundle)['recovery'])

    def test_external_invalid_toml_can_be_repaired_with_current_revision(self):
        info=import_profile(self.project,self.bundle);working=self.project/'profile/ntbox.toml'
        working.write_text('invalid = [',encoding='utf-8')
        broken=status(self.project,self.bundle);self.assertTrue(broken['validation_error'])
        repaired=save_file(self.project,self.bundle,'ntbox.toml',info['text'],broken['revision'])
        self.assertFalse(repaired['validation_error'])

    def test_new_redirect_can_be_added_without_moving_existing_data(self):
        info=import_profile(self.project,self.bundle)
        text=info['text']+'\n[[redirects]]\nsource = "C:\\\\NTBoxProfileFixture\\\\Data"\ntarget = ".ntbox/state/new-data"\n'
        save_file(self.project,self.bundle,'ntbox.toml',text,info['revision'])
        self.assertTrue(preview(self.project,self.bundle)['changes'])
        self.assertEqual(self.marker.read_bytes(),b'KEEP USER DATA')

    def test_typed_settings_change_same_source_with_stale_guard_and_no_portable_write(self):
        info=import_profile(self.project,self.bundle);before=self.files()
        saved=save_settings(self.project,self.bundle,{'application.arguments':['one arg','--two'],'processes.restricted_token':'host','redirects':[{'source':'C:/NTBoxSettingsFixture/Data','target':'.ntbox/state/extra'}]},info['revision'])
        self.assertEqual(saved['settings']['application.arguments'],['one arg','--two'])
        self.assertIn('restricted_token = "host"',saved['text']);self.assertEqual(before,self.files())
        with self.assertRaises(ValueError):save_settings(self.project,self.bundle,{'application.id':'stale'},info['revision'])
        with self.assertRaises(ValueError):save_settings(self.project,self.bundle,{'application.executable':'../outside.exe'},saved['revision'])
        self.assertEqual(status(self.project,self.bundle)['revision'],saved['revision'])
        self.assertTrue(preview(self.project,self.bundle)['changes'])
