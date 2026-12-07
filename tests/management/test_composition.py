import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.composition import operate
from ntbox.native_profile import parse_snapshot
from ntbox.project_identity import read,new_record,write_new
from ntbox.working_profile import import_profile,sha,preview,apply
from tools.package_lifecycle import package

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name=='nt','Native composition packaging requires Windows')
class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.bundle=self.root/'Source';(self.bundle/'App/docs').mkdir(parents=True)
        shutil.copy2(ROOT/'artifacts/runtime/native-zig/x64/lifecycle_app.exe',self.bundle/'App/main.exe')
        (self.bundle/'App/docs/readme.txt').write_text('Hello composition',encoding='utf-8')
        config=initialize(self.bundle,'App/main.exe','Composition fixture')
        config.write_text(config.read_text().replace('payload = "."','payload = "App"').replace('owned_keys = []','owned_keys = ["HKEY_CURRENT_USER\\\\CompositionTests"]'),encoding='utf-8')
        self.key='HKEY_CURRENT_USER'+chr(92)+'CompositionTests'
        (self.bundle/'.ntbox/registry/base.reg').write_text('Windows Registry Editor Version 5.00\n\n['+self.key+']\n"Name"="original"\n"Counter"=dword:0000002a\n"Raw"=hex(7b):00,ff,01\n\n['+self.key+chr(92)+'Optional]\n@="optional"\n',encoding='utf-8')
        package(config,'x64')
        self.pid=read(self.bundle/'.ntbox/project.json',portable=True)['project_id']
        self.project=self.root/'Lab/Fixture';self.project.mkdir(parents=True)
        write_new(self.project/'project.json',new_record('Composition fixture',project_id=self.pid),portable=False)
        import_profile(self.project,self.bundle)
        (self.bundle/'.ntbox/state').mkdir(parents=True,exist_ok=True)
        (self.bundle/'.ntbox/state/user.txt').write_text('USER DATA')
        self.before=self.files(self.bundle)

    def files(self,root):return {p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file()}
    def call(self,action,**args):return operate(self.project,self.bundle,dict(action=action,**args))
    def rev(self):return self.call('browse')['revision']
    def value(self,name):return 'value:'+json.dumps([self.key.casefold(),name.casefold()],separators=(',',':'))
    def select(self,node,included):return self.call('select',node=node,included=included,revision=self.rev())

    def test_tree_and_lossless_value_preview_have_explicit_origin(self):
        tree=self.call('browse');self.assertEqual(tree['children'][0]['label'],'App')
        text=self.call('read',node='file:App/docs/readme.txt')
        self.assertEqual(text['text'],'Hello composition');self.assertEqual(text['sha256'],sha(self.bundle/'App/docs/readme.txt'))
        self.assertEqual(Path(text['node']['origin']),self.bundle/'App/docs/readme.txt')
        raw=self.call('read',node=self.value('Raw'));self.assertEqual(raw['type'],123);self.assertEqual(raw['data_hex'],'00ff01')
        self.assertEqual(self.call('read',node=self.value('Counter'))['text'],'42')
        self.assertEqual(self.files(self.bundle),self.before)
        self.assertFalse((self.project/'profile/composition.json').exists())

    def test_choices_persist_and_old_revisions_cannot_overwrite(self):
        stale=self.rev();self.select('dir:App/docs',False)
        self.assertFalse(self.call('read',node='file:App/docs/readme.txt')['node']['included'])
        with self.assertRaises(ValueError):self.call('select',node='file:App/docs/readme.txt',included=True,revision=stale)
        self.select('file:App/docs/readme.txt',True)
        self.assertTrue(self.call('read',node='file:App/docs/readme.txt')['node']['included'])
        self.select('dir:App/docs',False)
        self.assertFalse(self.call('read',node='file:App/docs/readme.txt')['node']['included'])
        self.call('reset',revision=self.rev());self.assertTrue(self.call('read',node='file:App/docs/readme.txt')['node']['included'])

    def test_new_build_uses_file_and_registry_selection_without_user_state(self):
        self.select('file:App/docs/readme.txt',False);self.select(self.value('Name'),False)
        output=self.root/'Result';result=self.call('build',output=str(output),revision=self.rev())
        self.assertTrue((output/'Start.exe').is_file());self.assertTrue((output/'App/main.exe').is_file())
        self.assertFalse((output/'App/docs/readme.txt').exists());self.assertFalse((output/'.ntbox/state/user.txt').exists())
        self.assertFalse((output/'.ntbox/reports').exists());self.assertTrue(Path(result['report']).is_file())
        identity=read(output/'.ntbox/project.json',portable=True)
        self.assertEqual(identity['project_id'],self.pid);self.assertNotEqual(identity['build_id'],read(self.bundle/'.ntbox/project.json',portable=True)['build_id'])
        keys=parse_snapshot((output/'.ntbox/registry/base.reg').read_bytes())['keys']
        values=next(k['values'] for k in keys if k['path']==self.key)
        self.assertNotIn('Name',[v['name'] for v in values]);self.assertEqual(next(v for v in values if v['name']=='Raw')['data_hex'],'00ff01')
        self.assertEqual(self.files(self.bundle),self.before)
        self.assertFalse((output/'profile/composition.json').exists())

    def test_critical_files_and_existing_outputs_are_protected(self):
        for node in ('file:App/main.exe','dir:App'):
            with self.assertRaises(ValueError):self.select(node,False)
        self.assertFalse((self.project/'profile/composition.json').exists())
        with self.assertRaises(ValueError):self.call('build',output=str(self.bundle),revision=self.rev())
        with self.assertRaises(ValueError):self.call('build',output=str(self.project/'new'),revision=self.rev())
        self.assertEqual(self.files(self.bundle),self.before)

    def test_changed_source_and_concurrent_profile_edits_do_not_publish(self):
        (self.bundle/'App/docs/readme.txt').write_text('changed')
        with self.assertRaises(ValueError):self.call('read',node='file:App/docs/readme.txt')
        output=self.root/'Changed';self.assertRaises(ValueError,self.call,'build',output=str(output),revision=self.rev());self.assertFalse(output.exists())
        (self.bundle/'App/docs/readme.txt').write_text('Hello composition',encoding='utf-8')
        original=package
        def change(*args,**kwargs):
            value=original(*args,**kwargs);source=self.project/'profile/ntbox.toml';source.write_text(source.read_text()+'\n# concurrent edit\n');return value
        with patch('tools.package_lifecycle.package',side_effect=change):
            with self.assertRaises(ValueError):self.call('build',output=str(output),revision=self.rev())
        self.assertFalse(output.exists());self.assertFalse(list(self.root.glob('.ntbox-composition-*')))

    def test_exclusions_are_not_silently_ignored_by_old_profile_apply(self):
        prepared=preview(self.project,self.bundle)
        self.select(self.value('Name'),False)
        with self.assertRaisesRegex(ValueError,'исключения состава'):preview(self.project,self.bundle)
        with self.assertRaisesRegex(ValueError,'исключения состава'):apply(self.project,self.bundle,prepared['preview_id'])
        self.assertEqual(self.files(self.bundle),self.before)

    def test_removed_registry_resources_require_explicit_reset(self):
        self.select(self.value('Name'),False)
        source=self.project/'profile/.ntbox/registry/base.reg';source.write_text('Windows Registry Editor Version 5.00\n['+self.key+']\n',encoding='utf-8')
        self.assertTrue(self.call('browse')['missing_choices'])
        with self.assertRaises(ValueError):self.call('build',output=str(self.root/'Bad'),revision=self.rev())
        self.call('reset',revision=self.rev());self.assertEqual(self.call('browse')['missing_choices'],[])

    def test_request_boundaries_and_paging(self):
        with self.assertRaises(ValueError):self.call('read',node='file:../../secret')
        with self.assertRaises(ValueError):self.call('browse',offset=-1)
        with self.assertRaises(ValueError):self.call('browse',unexpected=True)
        with patch('ntbox.composition.LIMIT',1):
            first=self.call('browse',node='registry');self.assertLessEqual(len(first['children']),1)


if __name__=='__main__':unittest.main()
