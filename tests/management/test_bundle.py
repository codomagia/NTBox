import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from ntbox.bundle import initialize, load

ROOT = Path(__file__).resolve().parents[2]


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'Original'
        self.root.mkdir()
        (self.root / 'editor.exe').write_bytes(b'fixture, never executable')
        self.config = initialize(self.root, 'editor.exe', 'sample-editor')

    def test_drop_in_and_relocation(self):
        self.assertEqual(load(self.config)['paths']['executable'], self.root/'editor.exe')
        moved = self.root.parent/'Новый диск и папка'
        shutil.copytree(self.root, moved)
        result = load(moved/'ntbox.toml')
        self.assertEqual(result['paths']['executable'], moved/'editor.exe')
        self.assertFalse(result['runtime_ready'])

    def test_state_access_targets_stay_inside_state(self):
        from ntbox.state_access import access_paths
        original = self.config.read_text(encoding='utf-8')
        for targets in (['../outside'], ['C:/outside'], [''], ['bad./path'],
                        ['roaming/folder', 'Roaming/Folder'], ['roaming\\folder']):
            self.config.write_text(original + '\n[state_access]\nfull_control = ' + json.dumps(targets), encoding='utf-8')
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                load(self.config)
        self.config.write_text(original + '\n[state_access]\nfull_control = ["roaming/folder"]\n', encoding='utf-8')
        bundle = load(self.config)
        self.assertEqual(access_paths(bundle['config'], self.root, bundle['paths']['state']),
                         ['.ntbox/state/roaming/folder'])

    def test_credential_target_validation(self):
        original = self.config.read_text(encoding='utf-8')
        self.config.write_text(original + '\n[credentials]\ntargets = ["fixture:example"]\n', encoding='utf-8')
        self.assertEqual(load(self.config)['config']['credentials']['targets'], ['fixture:example'])
        for targets in (['Fixture', 'fixture'], ['x' * 128], [''], ['bad\0name']):
            self.config.write_text(original + '\n[credentials]\ntargets = ' + json.dumps(targets) + '\n', encoding='utf-8')
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                load(self.config)

    def test_capture_cli_and_missing_virtual_inputs(self):
        root=self.root.parent/'capture'; root.mkdir(); (root/'editor.exe').write_bytes(b'fixture')
        result=subprocess.run([sys.executable,str(ROOT/'src/management/tools/bundle.py'),'init',str(root),
            '--exe','editor.exe','--id','capture-test','--mode','capture'],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        (root/'.ntbox/registry/base.reg').unlink(); (root/'.ntbox/registry/paths.json').unlink()
        self.assertEqual(load(root/'ntbox.toml')['config']['application']['mode'],'capture')
        (root/'editor.exe').unlink()
        with self.assertRaisesRegex(ValueError,'Missing executable'): load(root/'ntbox.toml')

    def test_no_overwrite_or_escape(self):
        with self.assertRaises(ValueError):
            initialize(self.root, 'editor.exe', 'again')
        original = self.config.read_text(encoding='utf-8')
        for value in ('../escape.exe', 'C:/host.exe', '//server/share.exe'):
            self.config.write_text(original.replace('executable = "editor.exe"', f'executable = "{value}"'), encoding='utf-8')
            with self.subTest(value=value), self.assertRaises(ValueError):
                load(self.config)

    def test_unknown_fields_and_missing_executable(self):
        with self.config.open('a', encoding='utf-8') as f:
            f.write('\nmisspelled_setting = true\n')
        with self.assertRaises(ValueError): load(self.config)

    def test_independent_second_application(self):
        second=self.root.parent/'Viewer'
        (second/'App').mkdir(parents=True)
        (second/'App/viewer.exe').write_bytes(b'fixture')
        result=load(initialize(second,'App/viewer.exe','viewer'))
        self.assertEqual(result['config']['application']['id'],'viewer')
        self.assertEqual(result['paths']['working_directory'], second/'App')
        self.assertNotEqual(result['paths']['state'],load(self.config)['paths']['state'])

    def test_generic_adaptation_cli(self):
        reg=self.root/'.ntbox/registry/base.reg'
        reg.write_text('[HKEY_CURRENT_USER\\Sample]\n@="C:\\\\Example\\\\editor.exe"', encoding='utf-8')
        policy={'version':1, 'prefixes':[{'source':'C:\\Example', 'target':'.'}],
                'system_components':{},'state_values':[],'clear_history_keys':[]}
        (self.root/'.ntbox/registry/paths.json').write_text(json.dumps(policy), encoding='utf-8')
        subprocess.run([sys.executable,str(ROOT/'src/management/tools/adapt_paths.py'),'--config',str(self.config)],check=True,capture_output=True)
        overlay=json.loads((self.root/'.ntbox/generated/path-overlay.json').read_text(encoding='utf-8'))
        self.assertEqual(overlay['patches'][0]['binding']['relative'],'editor.exe')
        self.assertTrue(overlay['analysis_only'])
        self.assertNotIn('runtime_implemented',overlay)
        self.assertNotIn('ещё не реализован',(self.root/'.ntbox/reports/paths.md').read_text(encoding='utf-8'))

    def test_empty_initialized_profile_can_be_analyzed(self):
        subprocess.run([sys.executable,str(ROOT/'src/management/tools/adapt_paths.py'),'--config',str(self.config)],check=True,capture_output=True)
        overlay=json.loads((self.root/'.ntbox/generated/path-overlay.json').read_text(encoding='utf-8'))
        self.assertEqual(overlay['patches'],[])

    def test_process_policy_validation(self):
        original=self.config.read_text(encoding='utf-8')
        self.config.write_text(original+'\n[processes]\nrestricted_token = "host"\nprefer_system32 = true\n',encoding='utf-8')
        self.assertEqual(load(self.config)['config']['processes']['restricted_token'],'host')
        for setting in ('restricted_token = "guess"','prefer_system32 = "true"','prefer_system32 = 1','unknown = true'):
            self.config.write_text(original+'\n[processes]\n'+setting+'\n',encoding='utf-8')
            with self.subTest(setting=setting),self.assertRaises(ValueError):load(self.config)
        self.config.write_text(original.replace('mode = "portable"','mode = "capture"')+'\n[processes]\nrestricted_token = "host"\n',encoding='utf-8')
        with self.assertRaises(ValueError):load(self.config)

    def test_diagnostics_configuration_validation(self):
        original=self.config.read_text(encoding='utf-8')
        self.config.write_text(original+'\n[diagnostics]\nfile_trace = "all"\nfile_trace_max_bytes = 4096\n',encoding='utf-8')
        self.assertEqual(load(self.config)['config']['diagnostics']['file_trace'],'all')
        for settings in ('file_trace = "capture"','file_trace_max_bytes = 0','file_trace_max_bytes = true',
                         'file_trace_max_bytes = 268435457','registry_trace = "capture"',
                         'registry_trace_max_bytes = false','unknown = 1'):
            self.config.write_text(original+'\n[diagnostics]\n'+settings+'\n',encoding='utf-8')
            with self.subTest(settings=settings),self.assertRaises(ValueError): load(self.config)


class NamedBootstrapSchemaTests(unittest.TestCase):
    def test_named_entry_requires_complete_local_target_and_portable_empty_arguments(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);(root/'app.exe').write_bytes(b'fixture');(root/'entry.dll').write_bytes(b'fixture');(root/'parent.dll').write_bytes(b'fixture')
            config=initialize(root,'app.exe','entry schema')
            base=config.read_text(encoding='utf-8').replace('children = "inherit"','children = "inherit"\nbootstrap = "named-export"\nbootstrap_dll = "entry.dll"\nbootstrap_module = "parent.dll"\nbootstrap_export = "StartMain"')
            config.write_text(base,encoding='utf-8');self.assertEqual(load(config)['config']['application']['bootstrap'],'named-export')
            for invalid in [base.replace('StartMain','bad.name'),base.replace('StartMain',''),base.replace('parent.dll','../parent.dll'),base.replace('bootstrap_module = "parent.dll"','bootstrap_module = "absent.dll"'),base.replace('named-export','launcher'),base.replace('arguments = []','arguments = ["extra"]'),base.replace('mode = "portable"','mode = "capture"')]:
                with self.subTest(config=invalid):
                    config.write_text(invalid,encoding='utf-8')
                    with self.assertRaises(ValueError):load(config)
