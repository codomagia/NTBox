import json
from pathlib import Path
import tempfile
import unittest
from ntbox.bundle import initialize,load
from ntbox.registry_ownership import resolve
from ntbox.native_profile import compile_base


class RegistryOwnershipTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);(self.root/'App').mkdir();(self.root/'App/main.exe').write_bytes(b'app')
        self.config=initialize(self.root,'App/main.exe','fixture')
        self.config.write_text(self.config.read_text().replace('owned_keys = []','owned_keys = []\ncom_metadata = true'))
        (self.root/'App/types.tlb').write_bytes(b'fixture')
        (self.root/'.ntbox/registry/paths.json').write_text(json.dumps(dict(version=1,prefixes=[dict(source='C:\\Old',target='App')],system_components={},state_values=[],clear_history_keys=[])))
        self.reg=self.root/'.ntbox/registry/base.reg'
        self.guid='{A30400D1-000F-4877-89DD-5B9DA2857FF6}'
        self.iid='{D43ABC28-9D8D-441D-A9A0-C239C79C0F33}'
    def write(self,source='C:\\Old\\types.tlb',leaf='win32',hive='HKEY_CLASSES_ROOT'):
        lib=hive+'\\TypeLib\\'+self.guid
        interface=hive+'\\Interface\\'+self.iid
        self.reg.write_text('Windows Registry Editor Version 5.00\n['+lib+'\\1.0\\0\\'+leaf+']\n@='+json.dumps(source)+'\n['+interface+'\\TypeLib]\n@='+json.dumps(self.guid)+'\n')
        return lib,interface
    def test_local_metadata_and_related_interfaces_are_compiled(self):
        lib,interface=self.write();before=self.reg.read_bytes()
        bundle=load(self.config);roots,report=resolve(bundle,32)
        self.assertEqual(set(roots),{lib,interface})
        binary,stats=compile_base(bundle,'a'*64,32)
        self.assertEqual(stats['bindings'],1)
        self.assertIn('App/types.tlb'.encode('utf-16-le'),binary)
        self.assertNotIn(str(self.root).encode('utf-16-le'),binary)
        self.assertEqual(self.reg.read_bytes(),before)
        self.assertEqual(bundle['config']['registry']['owned_keys'],[])
        self.assertEqual({e['reason'] for e in report['evidence']},{'local-typelib-file','interface-of-local-typelib'})
    def test_missing_and_host_files_do_not_claim_metadata(self):
        for source in ('C:\\Old\\missing.tlb','C:\\Windows\\System32\\stdole2.tlb'):
            self.write(source);self.assertEqual(resolve(load(self.config),32)[0],[])
    def test_physical_hive_is_preserved_and_alias_has_no_synthesized_data(self):
        lib,interface=self.write(hive='HKEY_CURRENT_USER\\Software\\Classes')
        bundle=load(self.config);roots,report=resolve(bundle,32)
        self.assertIn(lib,roots);self.assertIn('HKEY_CLASSES_ROOT\\TypeLib\\'+self.guid,roots)
        binary,_=compile_base(bundle,'a'*64,32)
        self.assertNotIn(('HKEY_CLASSES_ROOT\\TypeLib\\'+self.guid).encode('utf-16-le'),binary)
        self.assertFalse(report['HKCR_merge_performed'])
    def test_opt_in_view_and_invalid_flag(self):
        self.write();self.assertEqual(resolve(load(self.config),64)[0],[])
        self.config.write_text(self.config.read_text().replace('com_metadata = true','com_metadata = false'))
        self.assertEqual(resolve(load(self.config),32),([],None))
        self.config.write_text(self.config.read_text().replace('com_metadata = false','com_metadata = 1'))
        with self.assertRaisesRegex(ValueError,'boolean'):load(self.config)
