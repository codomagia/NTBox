import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.bundle import load
from tools.package_manual import create


class ManualPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'source'
        (self.root / 'App').mkdir(parents=True)
        (self.root / 'App/editor.exe').write_bytes(b'fake application')
        self.config = initialize(self.root, 'App/editor.exe', 'fixture')
        # Initialize defaults to root payload; give the fixture a dedicated payload.
        text = self.config.read_text(encoding='utf-8').replace('payload = "."', 'payload = "App"')
        self.config.write_text(text, encoding='utf-8')
        self.destination = self.root.parent / 'manual preview'

    def fake_package(self, config, arch, **kwargs):
        root = config.parent
        (root / 'Start.exe').write_bytes(b'fake launcher')
        (root / '.ntbox/runtime').mkdir(parents=True, exist_ok=True)
        (root / '.ntbox/runtime/ntbox_runtime.dll').write_bytes(b'fake runtime')

    def test_fresh_copy_excludes_history_and_preserves_sample_and_hashes(self):
        for name in ('state', 'logs', 'build/history'):
            folder = self.root / name
            folder.mkdir(parents=True)
            (folder / 'old.bin').write_bytes(b'old diagnostic data')
        sample = self.root.parent / 'sample.gxw'
        sample.write_bytes(b'project copy')
        original = self.config.read_bytes()
        with patch('tools.package_manual.package', side_effect=self.fake_package):
            report = create(self.config, self.destination, project=sample)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual((self.destination / 'Projects/sample.gxw').read_bytes(), sample.read_bytes())
        self.assertFalse((self.destination / 'state').exists())
        self.assertFalse((self.destination / 'logs').exists())
        self.assertFalse((self.destination / 'build').exists())
        self.assertTrue(report['fresh_state'])
        for item in report['files']:
            self.assertEqual(hashlib.sha256((self.destination / item['path']).read_bytes()).hexdigest(), item['sha256'])
        self.assertFalse(list(self.destination.glob('*.cmd')))
        instructions=(self.destination/'READ ME.txt').read_text(encoding='utf-8-sig')
        self.assertIn('Start.exe',instructions)
        self.assertIn('.ntbox/state',instructions)
        self.assertNotIn('Works2',instructions)
        self.assertNotIn('--registry-test',instructions)

    def test_existing_destination_and_missing_sample_do_not_mutate(self):
        with self.assertRaisesRegex(ValueError, 'Missing sample'):
            create(self.config, self.destination, project=self.root / 'missing.gxw')
        self.assertFalse(self.destination.exists())
        self.destination.mkdir()
        marker = self.destination / 'user project.gxw'
        marker.write_bytes(b'preserve')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            create(self.config, self.destination)
        self.assertEqual(marker.read_bytes(), b'preserve')

    def test_nested_destination_is_rejected_before_creating_output(self):
        target = self.root / 'App/nested'
        with self.assertRaisesRegex(ValueError, 'overlaps'):
            create(self.config, target)
        self.assertFalse(target.exists())

    def test_selected_registry_replaces_source_without_copying_the_legacy_reg(self):
        bundle=load(self.config);configuration=bundle['config']
        configuration['registry']['snapshot']='.ntbox/registry/selected.reg'
        selected=self.root.parent/'selected.reg';selected.write_bytes(b'new selected registry')
        bundle['paths']['snapshot'].unlink()  # The previous REG is not even present.
        with patch('tools.package_manual.package',side_effect=self.fake_package):
            create(self.config,self.destination,configuration=configuration,resource_overrides={'snapshot':selected})
        self.assertEqual((self.destination/'.ntbox/registry/selected.reg').read_bytes(),selected.read_bytes())
        self.assertFalse((self.destination/bundle['paths']['snapshot'].relative_to(self.root)).exists())
        self.assertFalse(bundle['paths']['snapshot'].exists())

    def test_drop_in_payload_does_not_copy_state_tools_or_prior_plans(self):
        self.config.write_text(self.config.read_text().replace('payload = "App"','payload = "."'))
        for name in ('.ntbox/state/user.bin','.ntbox/logs/trace.jsonl','.ntbox/studio/old-draft','NTBox Studio UI.exe','NTBox Studio CLI.exe','Start.exe','.ntbox/launch.bin'):
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'old working data')
        with patch('tools.package_manual.package',side_effect=self.fake_package):
            create(self.config,self.destination)
        self.assertFalse((self.destination/'.ntbox/state').exists())
        self.assertFalse((self.destination/'.ntbox/logs').exists())
        self.assertFalse((self.destination/'.ntbox/studio').exists())
        self.assertFalse((self.destination/'NTBox Studio UI.exe').exists())
        self.assertEqual((self.root/'.ntbox/state/user.bin').read_bytes(),b'old working data')


if __name__ == '__main__':
    unittest.main()
