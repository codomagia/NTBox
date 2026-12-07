import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib
from ntbox.bundle import initialize,load
from ntbox.native_profile import compile_base,identity


class NativeProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); (self.root/'App').mkdir()
        (self.root/'App/test.exe').write_bytes(b'fixture')
        self.config=initialize(self.root,'App/test.exe','sample')
        text=self.config.read_text().replace('owned_keys = []',
            'owned_keys = [\'HKEY_CURRENT_USER\\Software\\Sample\']')
        self.config.write_text(text)
        self.reg=self.root/'.ntbox/registry/base.reg'
        self.reg.write_text('[HKEY_CURRENT_USER\\Software\\Sample]\n"x"=dword:1\n'
                            '[HKEY_CURRENT_USER\\Software\\SampleExtra]\n"excluded"="no"\n')
    def test_ownership_boundary_and_native_header(self):
        base,report=compile_base(load(self.config),'a'*64,32)
        self.assertEqual((report['keys'],report['values']),(1,1))
        self.assertNotIn('excluded'.encode('utf-16-le'),base)
        self.assertEqual(base[:4],b'NBS1')
        size,crc=struct.unpack_from('<II',base,36)
        self.assertEqual(size,len(base)-48); self.assertEqual(crc,zlib.crc32(base[48:]))
    def test_unresolved_owned_path_is_rejected(self):
        self.reg.write_text('[HKEY_CURRENT_USER\\Software\\Sample]\n"path"="C:\\\\Missing\\\\x.dll"\n')
        with self.assertRaisesRegex(ValueError,'unresolved path'):
            compile_base(load(self.config),'a'*64,32)
    def test_compiled_binding_has_no_absolute_bundle_root(self):
        self.reg.write_text('[HKEY_CURRENT_USER\\Software\\Sample]\n"path"="C:\\\\Old\\\\test.exe"\n')
        rules=self.root/'.ntbox/registry/paths.json'
        policy=json.loads(rules.read_text()); policy['prefixes']=[{'source':'C:\\Old','target':'App'}]
        rules.write_text(json.dumps(policy))
        base,report=compile_base(load(self.config),'a'*64,32)
        self.assertEqual(report['bindings'],1)
        self.assertNotIn(str(self.root).encode('utf-16-le'),base)
        self.assertIn('App/test.exe'.encode('utf-16-le'),base)
    def test_unresolved_paths_can_be_preserved_with_report(self):
        self.reg.write_text('[HKEY_CURRENT_USER\\Software\\Sample]\n"path"="C:\\\\Missing\\\\x.dll"\n')
        base,report=compile_base(load(self.config),'a'*64,32,allow_unresolved_paths=True)
        self.assertEqual(report['values'],1)
        self.assertEqual(report['bindings'],0)
        self.assertEqual(len(report['unresolved_paths']),1)
        self.assertEqual(report['unresolved_action'],'preserve-original')
        self.assertIn('C:\\Missing\\x.dll\0'.encode('utf-16-le'),base)
    def test_profile_identity_includes_view_and_unambiguous_inputs(self):
        self.assertNotEqual(identity(b'a',b'b',b'c',32),identity(b'a',b'b',b'c',64))
        self.assertNotEqual(identity(b'a',b'bc',b'd',32),identity(b'ab',b'c',b'd',32))
