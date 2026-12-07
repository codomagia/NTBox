import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from ntbox.bundle import initialize
from tools.prepare_diagnostic_bundle import prepare


class DiagnosticCopyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name); self.root=self.base/'source'; (self.root/'App/empty').mkdir(parents=True)
        (self.root/'App/test.exe').write_bytes(b'never executed')
        self.config=initialize(self.root,'App/test.exe','sample')
        self.config.write_text(self.config.read_text().replace('payload = "."','payload = "App"'))
    def test_independent_verified_copy_excludes_old_state(self):
        state=self.root/'.ntbox/state'; state.mkdir(); (state/'private.bin').write_bytes(b'old session')
        destination=self.base/'diagnostic'
        with patch('tools.prepare_diagnostic_bundle.package') as pack:
            self.assertEqual(prepare(self.config,destination),destination)
            pack.assert_called_once_with(destination/'ntbox.toml','x86',allow_unresolved_paths=False)
        self.assertFalse((destination/'.ntbox/state').exists())
        self.assertTrue((destination/'App/empty').is_dir())
        (destination/'App/test.exe').write_bytes(b'changed copy')
        self.assertEqual((self.root/'App/test.exe').read_bytes(),b'never executed')
        report=json.loads((destination/'.ntbox/reports/diagnostic-copy.json').read_text())
        self.assertFalse(report['application_executed']); self.assertEqual(len(report['files']),4)
    def test_existing_or_nested_destination_is_rejected(self):
        for destination in (self.root,self.root/'App/copy'):
            with self.subTest(destination=destination),self.assertRaises(ValueError): prepare(self.config,destination)
