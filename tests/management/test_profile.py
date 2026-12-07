import json
import tempfile
from pathlib import Path
import unittest
from tools.prepare_profile import prepare, verify


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / 'source'
        self.root = self.base / 'v3'
        for name in ('Vendor/Editor', 'GAC', 'System'):
            (self.source / name).mkdir(parents=True)
        (self.source / 'Vendor/Editor/main.exe').write_bytes(b'fixture only')
        self.reg = self.base / 'source.reg'
        self.reg.write_text('[HKEY_CURRENT_USER\\Test]\n@="value"', encoding='utf-8')

    def test_copy_is_independent_and_verifiable(self):
        result=prepare(self.source, self.reg, self.root)
        self.assertEqual(result['registry_snapshot'], 'registry/source.reg')
        self.assertTrue((self.root/'assets/registry/source.reg').is_file())
        (self.source / 'Vendor/Editor/main.exe').write_bytes(b'changed source')
        self.assertEqual(verify(self.root)['registry_keys'], 1)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            prepare(self.source, self.reg, self.root)

    def test_tampering_detected(self):
        prepare(self.source, self.reg, self.root)
        (self.root / 'assets/payload/Vendor/Editor/main.exe').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError, 'Integrity mismatch'):
            verify(self.root)

    def test_previous_import_manifest_remains_verifiable(self):
        prepare(self.source, self.reg, self.root)
        assets=self.root/'assets';manifest_path=assets/'manifest.json'
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        (assets/'registry/source.reg').rename(assets/'registry/turbo.reg')
        manifest.pop('registry_snapshot')
        for entry in manifest['files']:
            if entry['path']=='registry/source.reg':entry['path']='registry/turbo.reg'
        manifest_path.write_text(json.dumps(manifest),encoding='utf-8')
        self.assertEqual(verify(self.root)['registry_keys'],1)

    def test_manifest_snapshot_must_be_an_integrity_checked_resource(self):
        prepare(self.source, self.reg, self.root)
        manifest_path=self.root/'assets/manifest.json'
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['registry_snapshot']='../../outside.reg'
        manifest_path.write_text(json.dumps(manifest),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'not listed in the manifest'):verify(self.root)

    def test_derived_profile_tampering_detected(self):
        prepare(self.source, self.reg, self.root)
        (self.root / 'build/registry.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Derived registry'):
            verify(self.root)

    def test_malformed_registry_does_not_create_assets(self):
        self.reg.write_text('[HKEY_CURRENT_USER\\Test]\n@=invalid')
        with self.assertRaises(ValueError):
            prepare(self.source, self.reg, self.root)
        self.assertFalse((self.root / 'assets').exists())

    def test_explicit_directory_selection(self):
        source=self.base/'generic'
        (source/'Editor').mkdir(parents=True)
        (source/'Editor/main.exe').write_bytes(b'generic fixture')
        result=prepare(source,self.reg,self.root,directories=['Editor'])
        self.assertEqual(len(result['files']),2)
        self.assertTrue((self.root/'assets/payload/Editor/main.exe').exists())
        verify(self.root)
