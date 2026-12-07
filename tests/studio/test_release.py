"""Exercise the distributable outside the source tree, without host Python/Git."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts.build_release import build,verify
from ntbox.bundle import initialize

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name=='nt','Windows release')
class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (Path(sys.executable).parent/'Lib').is_dir():raise unittest.SkipTest('A CPython home with stdlib is required')
        cls.temp=tempfile.TemporaryDirectory(prefix='NTBox release tests ')
        cls.addClassCleanup(cls.temp.cleanup);cls.base=Path(cls.temp.name)
        cls.release=cls.base/'Перенесённая Studio'
        original=cls.base/'Initial release'
        build('1.0.5',Path(sys.executable).parent,original,allow_dirty=True)
        if not original.resolve().is_relative_to(cls.base.resolve()) or cls.release.exists():raise ValueError('Invalid test move')
        original.rename(cls.release)
        cls.cli=cls.release/'NTBox Studio CLI.exe'
        cls.env={k:v for k,v in os.environ.items() if not k.startswith(('NTBOX_','PYTHON'))}
        cls.env.update(PATH=str(Path(os.environ['WINDIR'])/'System32'),PYTHONPATH='nonexistent-source',PYTHONHOME='nonexistent-python')

    def fixture(self):
        temp=tempfile.TemporaryDirectory(dir=self.base);self.addCleanup(temp.cleanup)
        base=Path(temp.name);source=base/'Source';(source/'App').mkdir(parents=True)
        shutil.copy2(ROOT/'artifacts/runtime/native-zig/x64/registry_app.exe',source/'App/main.exe')
        config=initialize(source,'App/main.exe','release fixture')
        config.write_text(config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"'),encoding='utf-8')
        return base,source

    def run_hidden(self,command):
        result=subprocess.run(list(map(str,command)),cwd=self.base,env=self.env,capture_output=True,
            encoding='utf-8',timeout=35,creationflags=subprocess.CREATE_NO_WINDOW)
        detail=result.stdout+result.stderr
        if result.returncode and len(command)>3 and Path(command[0]).name=='Harness.exe':
            error=Path(str(command[3])+'.error')
            if error.exists():detail+=error.read_text(encoding='utf-8-sig')
        self.assertEqual(result.returncode,0,detail)
        return result

    def test_manifest_and_checksum_list_detect_mutation(self):
        before=verify(self.release);self.assertFalse((self.release/'.git').exists())
        readme=self.release/'README.txt';data=readme.read_bytes()
        try:
            readme.write_bytes(data+b'changed')
            with self.assertRaisesRegex(ValueError,'differ'):verify(self.release)
        finally:readme.write_bytes(data)
        self.assertEqual(verify(self.release)['files'],before['files'])
        with self.assertRaisesRegex(ValueError,'already exists'):
            build('1.0.5',Path(sys.executable).parent,self.release,allow_dirty=True)

    def test_preparation_from_snapshots_uses_embedded_backend_without_existing_portable(self):
        base,source=self.fixture();workspace=base/'Wizard workspace';host=base/'Observed host';host.mkdir()
        cli=self.release/'NTBox Projects CLI.exe'
        def command(operation,*args):
            return json.loads(self.run_hidden([cli,operation,'--workspace',workspace,*args]).stdout)
        project=Path(command('create','--name','Новый проект')['path'])
        pid=json.loads((project/'project.json').read_text())['project_id']
        state=command('prepare-status','--project-id',pid)['result']
        self.assertFalse((project/'preparation').exists())
        def operation(command_name,**extra):
            nonlocal state
            request=base/'request.json';request.write_text(json.dumps(dict(revision=state['revision'],**extra)),encoding='utf-8')
            state=command('prepare-'+command_name,'--project-id',pid,'--input',request)['result']
        operation('configure',name='Embedded wizard fixture',installer='',scope=dict(file_roots=[str(host)],registry_scopes=[]))
        operation('before');operation('installed')
        application=host/'Program';shutil.copytree(source/'App',application)
        operation('after')
        row=state['resources'][0]
        self.assertFalse(row['collect']);self.assertFalse(row['virtualize'])
        operation('selection',choices=[dict(id=row['id'],collect=True,virtualize=True)])
        destination=workspace/'Portables/Fresh'
        operation('build',executable=str(application/'main.exe'),destination=str(destination),architecture='x64')
        self.assertEqual(json.loads((destination/'.ntbox/project.json').read_text())['project_id'],pid)
        self.assertTrue((destination/'Start.exe').is_file())
        self.assertFalse((destination/'python').exists());self.assertFalse((destination/'preparation').exists())
        self.assertFalse(state['output']['portability_validated'])

    def test_cli_selects_embedded_backend_and_python_without_path(self):
        info=json.loads(self.run_hidden([self.cli,'capabilities']).stdout)
        self.assertTrue(info['bundled_backend']);self.assertTrue(info['bundled_python'])
        base,source=self.fixture();output=base/'Prepared'
        result=json.loads(self.run_hidden([self.cli,'package','--bundle',source,'--output',output,'--no-history']).stdout)
        self.assertEqual(result['status'],'completed')
        self.assertFalse((output/'NTBox Studio UI.exe').exists())
        self.assertFalse((output/'NTBox Studio CLI.exe').exists())
        self.assertFalse((output/'python').exists())
        self.assertFalse((output/'backend').exists())
        self.assertEqual(json.loads((output/'build-info.json').read_text())['source_release'],'1.0.5')
        check=json.loads(self.run_hidden([self.cli,'check','--bundle',output,'--no-history']).stdout)
        self.assertEqual(check['errors'],[])
        verify(self.release)

    def test_python_package_works_with_source_tree_access_blocked(self):
        base,source=self.fixture();output=base/'Audit blocked source'
        code='''import sys,os,runpy
blocked=os.path.normcase(os.path.abspath(sys.argv[1]));script=sys.argv[2];sys.argv=sys.argv[2:]
def audit(event,args):
    if event in ('open','os.listdir','os.scandir') and args and isinstance(args[0],(str,bytes)):
        path=os.path.normcase(os.path.abspath(os.fsdecode(args[0])))
        if path==blocked or path.startswith(blocked+os.sep):raise RuntimeError('Source tree access blocked: '+path)
sys.addaudithook(audit)
runpy.run_path(script,run_name='__main__')
'''
        result=self.run_hidden([self.release/'python/python.exe','-B','-c',code,ROOT,
            self.release/'backend/tools/operations_backend.py','package','--bundle',source,'--output',output,'--arch','x64'])
        self.assertTrue(json.loads(result.stdout)['fresh_state'])
        self.assertTrue((output/'Start.exe').is_file())
        verify(self.release)

    def test_gui_finds_release_backend_without_development_directory(self):
        base,source=self.fixture();output=base/'gui.json'
        self.run_hidden([self.release/'NTBox Studio UI.exe','--simple-ui-test',source/'ntbox.toml',output])
        info=json.loads(output.read_text(encoding='utf-8'))
        self.assertTrue(info['backend_available']);self.assertTrue(info['bundled_python'])
        self.assertTrue(info['home']);verify(self.release)

    def test_project_ui_and_catalog_ship_and_run_without_source_dependencies(self):
        manifest=verify(self.release)
        self.assertEqual(manifest['channel'],'experimental')
        self.assertFalse(manifest['stable_public_release'])
        base,unused=self.fixture();workspace=base/'Workspace'
        projects=self.release/manifest['entry_points']['projects_cli']
        result=json.loads(self.run_hidden([projects,'create','--name','Release project','--workspace',workspace]).stdout)
        self.assertTrue(result['success'])
        data=json.loads(self.run_hidden([projects,'list','--workspace',workspace]).stdout)
        self.assertEqual(data['projects'][0]['name'],'Release project')
        picture=base/'studio.png'
        self.run_hidden([self.release/manifest['entry_points']['studio'],'--workspace',workspace,'--render',picture])
        self.assertEqual(picture.read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
        verify(self.release)

    def test_working_profile_import_edit_preview_apply_from_embedded_backend(self):
        from ntbox.project_identity import read,new_record,write_new
        base,source=self.fixture();config=source/'ntbox.toml'
        config.write_text(config.read_text(encoding='utf-8').replace('owned_keys = []','owned_keys = '+json.dumps(['HKEY_CURRENT_USER\\Software\\ReleaseProfileFixture'])),encoding='utf-8')
        output=base/'Prepared'
        self.run_hidden([self.cli,'package','--bundle',source,'--output',output,'--no-history'])
        record=read(output/'.ntbox/project.json',portable=True);workspace=base/'Workspace'
        projects=self.release/'NTBox Projects CLI.exe'
        created=json.loads(self.run_hidden([projects,'from-portable','--path',output,'--workspace',workspace]).stdout)
        self.assertEqual(created['project_id'],record['project_id'])
        project=Path(created['path']);self.assertTrue((project/'project.json').is_file())
        common=['--project-id',record['project_id'],'--path',output,'--workspace',workspace]
        self.run_hidden([projects,'connect',*common])
        def operation(name,*extra):return json.loads(self.run_hidden([projects,'profile-'+name,*common,*extra]).stdout)['result']
        info=operation('import');self.assertTrue(info['imported'])
        edit=base/'edit.txt';edit.write_text(info['text'].replace('arguments = []','arguments = ["profile-edit"]'),encoding='utf-8')
        saved=operation('save','--file','ntbox.toml','--input',edit,'--revision',info['revision'])
        settings=base/'settings.json';settings.write_text(json.dumps({'application.id':'Typed published settings','diagnostics.file_trace':'failures'}),encoding='utf-8')
        typed=operation('settings','--input',settings,'--revision',saved['revision'])
        self.assertEqual(typed['settings']['application.id'],'Typed published settings')
        self.assertEqual(typed['settings']['application.arguments'],['profile-edit'])
        plan=operation('preview');self.assertTrue(plan['changes'])
        result=operation('apply','--preview-id',plan['preview_id']);self.assertTrue(result['success'])
        self.assertNotEqual(read(output/'.ntbox/project.json',portable=True)['build_id'],record['build_id'])
        self.assertEqual(json.loads(self.run_hidden([self.cli,'check','--bundle',output,'--no-history']).stdout)['errors'],[])
        picture=base/'working-profile.png'
        self.run_hidden([self.release/'NTBox Studio exp 2.0.0.exe','--workspace',workspace,'--render',picture])
        self.assertTrue(picture.is_file());verify(self.release)
        # Drive the form in a relocated complete kit, using its embedded backend.
        sys.path.insert(0,str(ROOT/'tests/studio/wizard'))
        from test_profile_editor import build_harness
        kit=base/'Moved GUI kit';shutil.copytree(self.release,kit)
        harness=build_harness(kit,gui=kit/'NTBox Studio exp 2.0.0.exe')
        self.run_hidden([harness,workspace,record['project_id'],base/'form-save.png','edit'])
        final=operation('status')
        self.assertEqual(final['settings']['application.id'],'Settings UI roundtrip')
        self.assertEqual(final['settings']['application.arguments'],['profile-edit'])
        # Table edits must also emit TOML understood by the shared C# checker.
        self.run_hidden([harness,workspace,record['project_id'],base/'table-save.png','tables','920','600'])
        table_plan=operation('preview');operation('apply','--preview-id',table_plan['preview_id'])
        self.assertEqual(json.loads(self.run_hidden([self.cli,'check','--bundle',output,'--no-history']).stdout)['errors'],[])
        verify(self.release)
