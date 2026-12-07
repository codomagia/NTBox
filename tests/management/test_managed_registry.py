import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from ntbox.bundle import initialize, load
from ntbox.managed_registry import Resolver, identity, read_metadata, FRAMEWORK
from ntbox.com_registry import text
from ntbox.profile_preparation import candidate, dumps_config


def assembly(name, version='1.0.0.0'):
    return name + ', Version=' + version + ', Culture=neutral, PublicKeyToken=null'


class ManagedSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'App').mkdir(); (self.root/'App/main.exe').write_bytes(b'app')
        self.config = initialize(self.root, 'App/main.exe', 'fixture')
        self.bundle = load(self.config)
        self.available = {}; self.metadata = {}
        self.add('App/renamed.dll', assembly('Server'), [assembly('Dep')])
        self.add('App/sub/dep.dll', assembly('Dep'), [assembly('Server'),
            'System.Data, Version=2.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089'])
        strings = {'':'mscoree.dll', 'Assembly':assembly('Server'), 'Class':'Fixture.Server',
                   'RuntimeVersion':'v2.0.50727'}
        self.values = {k.casefold():dict(type=1,data_hex=(v+'\0').encode('utf-16-le').hex()) for k,v in strings.items()}
        self.pe = patch('ntbox.managed_registry.managed_pe'); self.pe.start(); self.addCleanup(self.pe.stop)

    def add(self, relative, name, refs=(), data=b'assembly'):
        path = self.root/relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        self.available[relative.casefold()] = relative
        self.metadata[str(path)] = dict(identity=name, runtime='v2.0.50727', references=list(refs))

    def reader(self, paths, mode):
        return {str(p):self.metadata.get(str(p), dict(error='native PE', references=[])) for p in paths}

    def resolver(self): return Resolver(self.bundle, 'x86', self.available, self.reader)

    def test_identity_closure_cycle_framework_and_no_basename_guess(self):
        resolver = self.resolver(); server, managed = resolver.resolve(self.values, text)
        self.assertEqual(server, 'App/renamed.dll')
        self.assertEqual(managed['dependencies'], ['App/sub/dep.dll'])
        self.assertEqual(resolver.report['resolutions'][0]['host_framework'][0]['reason'], 'framework-contract')

    def test_missing_dependency_is_not_silently_served_by_host(self):
        self.metadata[str(self.root/'App/sub/dep.dll')]['references'] = [assembly('Missing')]
        with self.assertRaisesRegex(ValueError, 'Missing payload assembly'): self.resolver().resolve(self.values, text)

    def test_same_identity_different_bytes_rejected_identical_copies_deduplicated(self):
        self.add('App/second.dll', assembly('Server'), [assembly('Dep')], b'different')
        with self.assertRaisesRegex(ValueError, 'Ambiguous'): self.resolver().resolve(self.values, text)
        (self.root/'App/second.dll').write_bytes(b'assembly')
        server, _ = self.resolver().resolve(self.values, text)
        self.assertEqual(server, 'App/renamed.dll')

    def test_codebase_mapping_identity_and_remote_uri_rejected(self):
        self.bundle['paths']['path_rules'].write_text(json.dumps(dict(version=1,
            prefixes=[dict(source='C:\\Old Folder',target='App')], system_components={})))
        def codebase(value): self.values['codebase'] = dict(type=1,data_hex=(value+'\0').encode('utf-16-le').hex())
        codebase('file:///C:/Old%20Folder/renamed.dll')
        self.assertEqual(self.resolver().resolve(self.values, text)[0], 'App/renamed.dll')
        codebase('file://remote/C:/Old%20Folder/renamed.dll')
        with self.assertRaisesRegex(ValueError, 'local file'): self.resolver().resolve(self.values, text)
        codebase('file:///C:/Old%20Folder/sub/dep.dll')
        with self.assertRaisesRegex(ValueError, 'identity mismatch'): self.resolver().resolve(self.values, text)

    def test_runtime_mismatch_and_unknown_framework_token_fail(self):
        self.metadata[str(self.root/'App/renamed.dll')]['runtime'] = 'v4.0.30319'
        with self.assertRaisesRegex(ValueError, 'disagree'): self.resolver().resolve(self.values, text)
        self.metadata[str(self.root/'App/renamed.dll')]['runtime'] = 'v2.0.50727'
        self.metadata[str(self.root/'App/sub/dep.dll')]['references'] = [assembly('System.Data')]
        with self.assertRaisesRegex(ValueError, 'Missing payload assembly'): self.resolver().resolve(self.values, text)

    def test_complete_identity_required(self):
        for value in ('Server', assembly('Server')+', Version=2.0.0.0', assembly('Server').replace('neutral','en-US')):
            with self.assertRaises(ValueError): identity(value)

    def test_candidate_does_not_mutate_reference_and_roundtrips_nested_toml(self):
        self.bundle['config']['com'] = dict(classes=[dict(clsid='{B1B2586D-9D61-49CD-8E22-6EF8D055A409}',
            server='App/renamed.dll',threading_model='Both',managed=dict(assembly_name='Server',
            assembly_version='1.0.0.0',class_name='Fixture.Server',runtime_version='v2.0.50727'))])
        original = json.dumps(self.bundle['config'],sort_keys=True)
        before = self.config.read_bytes()
        with patch('ntbox.profile_preparation.resolve',return_value=([],{})), patch(
                'ntbox.profile_preparation.resolve_classes',return_value=(self.bundle['config']['com']['classes'],{})):
            prepared, report = candidate(self.bundle)
        self.assertEqual(prepared['com']['classes'], [])
        self.assertFalse(report['all_policy_automatic'])
        self.assertEqual(json.dumps(self.bundle['config'],sort_keys=True), original)
        self.assertEqual(self.config.read_bytes(), before)
        import tomllib
        self.assertEqual(tomllib.loads(dumps_config(self.bundle['config'])),self.bundle['config'])
        self.assertEqual(tomllib.loads(dumps_config(prepared)),prepared)

    def test_candidate_refuses_to_drop_an_unreproduced_override(self):
        self.bundle['config']['com'] = dict(classes=[dict(clsid='{B1B2586D-9D61-49CD-8E22-6EF8D055A409}')])
        with patch('ntbox.profile_preparation.resolve_classes',return_value=([],{})):
            with self.assertRaisesRegex(ValueError,'Cannot automatically reproduce'): candidate(self.bundle)


CSC = Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'


@unittest.skipUnless(os.name=='nt' and CSC.is_file(), 'Installed Framework 4 compiler required')
class RealMetadataTests(unittest.TestCase):
    def test_framework_contract_tokens_match_installed_framework_metadata(self):
        from scripts.build_metadata import build
        with tempfile.TemporaryDirectory() as name:
            helper=build(Path(name)/'reader.exe')
            paths=[CSC.parent/(key+'.dll') for key in FRAMEWORK if (CSC.parent/(key+'.dll')).is_file()]
            for item in read_metadata(paths,'index',helper).values():
                key=identity(item['identity'])
                self.assertEqual(FRAMEWORK[key[0]],key[3])

    def test_real_metadata_dependency_and_static_constructor_not_executed(self):
        from scripts.build_metadata import build
        with tempfile.TemporaryDirectory(prefix='Metadata Unicode тест ') as name:
            root=Path(name);helper=build(root/'reader.exe')
            source=root/'source.cs';dep=root/'Dependency.dll';server=root/'Renamed.dll';marker=root/'executed.txt'
            source.write_text('public class Dependency { public static int Value=42; }',encoding='utf-8')
            subprocess.run([str(CSC),'/nologo','/target:library','/out:'+str(dep),str(source)],check=True,capture_output=True)
            source.write_text('public class Trap { static Trap() { System.IO.File.WriteAllText('+json.dumps(str(marker))+',"executed"); } public static int Value() { return Dependency.Value; } }',encoding='utf-8')
            subprocess.run([str(CSC),'/nologo','/target:library','/reference:'+str(dep),'/out:'+str(server),str(source)],check=True,capture_output=True)
            indexed=read_metadata([dep,server], 'index', helper)
            self.assertEqual(identity(indexed[str(server)]['identity'])[0], 'renamed')
            inspected=read_metadata([server], 'inspect', helper)[str(server)]
            self.assertTrue(any(identity(n)[0]=='dependency' for n in inspected['references']))
            self.assertEqual(inspected['runtime'], 'v4.0.30319')
            self.assertFalse(marker.exists())
