import json
from pathlib import Path
import struct
import tempfile
import unittest
from ntbox.bundle import initialize, load
from ntbox.com_registry import discover, resolve
from ntbox.com_plan import compile_com


class RegistryComTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); (self.root/'App').mkdir()
        (self.root/'App/main.exe').write_bytes(b'fixture')
        self.config = initialize(self.root, 'App/main.exe', 'fixture')
        self.config.write_text(self.config.read_text(encoding='utf-8')+'\n[com]\nregistry_discovery = true\n', encoding='utf-8')
        dos = bytearray(64); dos[:2] = b'MZ'; struct.pack_into('<I', dos, 60, 64)
        pe = bytearray(24); pe[:4] = b'PE\0\0'
        struct.pack_into('<H', pe, 4, 0x14c); struct.pack_into('<H', pe, 22, 0x2000)
        (self.root/'App/server.dll').write_bytes(dos+pe)
        self.policy = self.root/'.ntbox/registry/paths.json'
        self.policy.write_text(json.dumps(dict(version=1, prefixes=[dict(source='C:\\Old', target='App')],
            system_components={}, state_values=[], clear_history_keys=[])), encoding='utf-8')
        self.snapshot = self.root/'.ntbox/registry/base.reg'
        self.guid = '{B1B2586D-9D61-49CD-8E22-6EF8D055A409}'

    def key(self, prefix='HKEY_CLASSES_ROOT\\CLSID', server='C:\\Old\\server.dll', threading='Both', extra=''):
        return ('\n['+prefix+'\\'+self.guid+'\\InprocServer32]\n@='+json.dumps(server)+
                '\n"ThreadingModel"='+json.dumps(threading)+'\n'+extra)

    def write(self, *keys):
        self.snapshot.write_text('Windows Registry Editor Version 5.00\n'+''.join(keys), encoding='utf-8')

    def test_deduplicate_views_provenance_and_relocatable_plan(self):
        self.write(self.key(), self.key('HKEY_CLASSES_ROOT\\Wow6432Node\\CLSID'))
        before = self.snapshot.read_bytes()
        bundle = load(self.config); entries, report = resolve(bundle, 'x86')
        self.assertEqual(len(entries), 1); self.assertEqual(report['summary'], {'selected':2})
        self.assertEqual(len(report['registrations'][0]['server_sha256']), 64)
        plan, manifests = compile_com(bundle, 'x86')
        self.assertEqual(plan[:8], b'NBC1\1\0\0\0')
        self.assertNotIn(str(self.root).encode('utf-16-le'), plan)
        self.assertEqual(self.snapshot.read_bytes(), before)
        self.assertEqual(bundle['config']['registry']['owned_keys'], [])
        self.assertEqual(len(manifests), 1)
        self.assertEqual(discover(bundle, 'x64')['classes'], [])

    def test_conflicting_views_are_reported_without_guessing(self):
        self.write(self.key(), self.key('HKEY_CLASSES_ROOT\\Wow6432Node\\CLSID', threading='Apartment'))
        report = discover(load(self.config), 'x86')
        self.assertEqual(report['classes'], []); self.assertEqual(len(report['conflicts']), 1)

    def test_missing_system_managed_and_invalid_values_not_activated(self):
        for key, status in ((self.key(server='C:\\Old\\missing.dll'),'missing'),
                            (self.key(server='C:\\Windows\\System32\\system.dll'),'host'),
                            (self.key(extra='"Assembly"="Managed"\n'),'review'),
                            (self.key(threading='unknown'),'review'),
                            (self.key(server='C:\\Old\\server.dll --bad'),'review')):
            with self.subTest(key=key):
                self.write(key); report = discover(load(self.config), 'x86')
                self.assertEqual(report['classes'], []); self.assertEqual(report['registrations'][0]['status'], status)

    def test_explicit_override_and_opt_in(self):
        self.write(self.key())
        self.config.write_text(self.config.read_text(encoding='utf-8')+'\n[[com.classes]]\nclsid = "'+self.guid+'"\nserver = "App/server.dll"\nthreading_model = "Apartment"\n', encoding='utf-8')
        entries, report = resolve(load(self.config), 'x86')
        self.assertEqual(len(entries), 1); self.assertEqual(entries[0]['threading_model'], 'Apartment')
        self.assertEqual(len(report['explicit_overrides']), 1)
        self.config.write_text(self.config.read_text(encoding='utf-8').replace('registry_discovery = true', 'registry_discovery = false'), encoding='utf-8')
        entries, report = resolve(load(self.config), 'x86')
        self.assertIsNone(report); self.assertEqual(len(entries), 1)

    def test_physical_hive_identity_and_invalid_flag(self):
        self.write(self.key('HKEY_LOCAL_MACHINE\\Software\\Classes\\CLSID'),
                   self.key('HKEY_CURRENT_USER\\Software\\Classes\\CLSID', threading='Free'))
        report = discover(load(self.config), 'x86')
        self.assertEqual(len(report['conflicts']), 1)
        self.assertTrue(report['registrations'][0]['key'].startswith('HKEY_'))
        self.config.write_text(self.config.read_text(encoding='utf-8').replace('registry_discovery = true', 'registry_discovery = 1'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'boolean'): load(self.config)
