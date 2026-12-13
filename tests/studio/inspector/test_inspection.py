"""Exercise the compiled read-only inspector, including unsafe and corrupt inputs."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[3]
EXE = ROOT / 'artifacts/studio/inspector/NTBox Inspector.exe'


def nbs(records):
    payload = b''
    for mode, view, path, name, kind, raw in records:
        key = (path + '\0').encode('utf-16-le')
        value = (name + '\0').encode('utf-16-le') if name is not None else b''
        payload += struct.pack('<6I', mode, view, len(key) // 2, len(value) // 2, kind, len(raw))
        payload += key + value + raw
    return b'NBS1' + bytes(32) + struct.pack('<3I', len(payload), zlib.crc32(payload), 0) + payload


class InspectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt' or not EXE.is_file():
            raise unittest.SkipTest('Build Studio exp first on Windows')

    def setUp(self):
        parent = ROOT / 'artifacts/studio/inspector/tests'
        parent.mkdir(exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.directory.cleanup)
        self.temp = Path(self.directory.name)
        self.bundle = self.temp / 'комплект с пробелами'
        for name in ('App', '.ntbox/registry', 'state', 'logs'):
            (self.bundle / name).mkdir(parents=True, exist_ok=True)
        (self.bundle / 'App/app.exe').write_bytes(b'MZ_DO_NOT_EXECUTE')
        self.config = self.bundle / 'ntbox.toml'
        self.config.write_text('''version = 1
[application]
id = "Inspector fixture"
executable = "App/app.exe"
working_directory = "App"
arguments = ["", "тест с пробелами"]
mode = "portable"
children = "inherit"
[storage]
payload = "App"
state = "state"
logs = "logs"
[registry]
snapshot = ".ntbox/registry/base.reg"
path_rules = ".ntbox/registry/paths.json"
owned_keys = ["HKEY_CURRENT_USER\\\\Software\\\\InspectorFixture"]
''', encoding='utf-8')
        (self.bundle / '.ntbox/registry/base.reg').write_text(
            'Windows Registry Editor Version 5.00\r\n; кириллица\r\n', encoding='utf-16')
        (self.bundle / '.ntbox/registry/paths.json').write_text('{"version":1,"rules":[]}', encoding='utf-8')

    def inspect(self, name='inspection.json'):
        output = self.temp / name
        result = subprocess.run([str(EXE), '--inspect', str(self.bundle), str(output)],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(output.read_text(encoding='utf-8'))

    def test_inventory_and_all_settings_are_read_only_with_explicit_defaults(self):
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.bundle.rglob('*') if p.is_file()}
        result = self.inspect()
        settings = {row['Key']: row for row in result['Settings']}
        self.assertEqual(json.loads(settings['application.arguments']['Value']), ['', 'тест с пробелами'])
        self.assertEqual(settings['application.executable']['Resolved'], str(self.bundle / 'App/app.exe'))
        self.assertIn('По умолчанию', settings['processes.restricted_token']['Origin'])
        self.assertTrue(result['InventoryComplete'])
        self.assertEqual(result['Bytes'], sum(p.stat().st_size for p in self.bundle.rglob('*') if p.is_file()))
        self.assertEqual(sum(g['Files'] for g in result['Groups']), len(result['Files']))
        self.assertFalse(result['PlansMatch'])
        self.assertEqual(before, {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in self.bundle.rglob('*') if p.is_file()})
        text = next(p for p in result['Sources'] if p['Path'].endswith('base.reg'))
        self.assertIn('кириллица', text['Text'])

    def test_registry_view_type_and_unknown_bytes_remain_visible(self):
        key = r'HKEY_CURRENT_USER\Software\InspectorFixture'
        raw = nbs([(0, 32, key, None, 0, b''), (1, 32, key, 'counter', 4, struct.pack('<I', 42)),
                   (0, 64, key, None, 0, b''), (1, 64, key, 'custom', 99, b'\x00\xff')])
        (self.bundle / 'state/registry-test.bin').write_bytes(raw)
        source = next(p for p in self.inspect()['Sources'] if p['Path'] == 'state/registry-test.bin')
        self.assertEqual(source['Keys'], 2)
        self.assertEqual(source['Values'], 2)
        for token in ('view=32', 'view=64', 'type=4', '42', 'type=99', '00 FF'):
            self.assertIn(token, source['Text'])

    def test_credential_bytes_are_not_shown_in_registry_preview(self):
        key = r'HKEY_CURRENT_USER\Software\NTBox\PortableCredentials'
        raw = nbs([(0, 64, key, None, 0, b''),
                   (1, 64, key, 'test-entry', 3, b'\x11\x22\x33\x44')])
        (self.bundle / 'state/registry-test.bin').write_bytes(raw)
        source = next(p for p in self.inspect()['Sources'] if p['Path'] == 'state/registry-test.bin')
        self.assertIn('данные входа скрыты', source['Text'])
        self.assertNotIn('11 22 33 44', source['Text'])

    def test_corrupt_crc_is_reported_instead_of_decoding_registry(self):
        data = bytearray(nbs([(0, 64, 'HKEY_CURRENT_USER', None, 0, b'')]))
        data[-1] ^= 1
        (self.bundle / '.ntbox/base.bin').write_bytes(data)
        source = next(p for p in self.inspect()['Sources'] if p['Path'] == '.ntbox/base.bin')
        self.assertEqual(source['Status'], 'Не прочитано')
        self.assertIn('CRC', source['Text'])

    def test_registry_larger_than_16_mib_still_reports_records_with_bounded_preview(self):
        key = r'HKEY_CURRENT_USER\Software\LargeFixture'
        (self.bundle / 'state/registry-test.bin').write_bytes(nbs([
            (0, 64, key, None, 0, b''), (1, 64, key, 'blob', 3, bytes(16 * 1024 * 1024))]))
        source = next(p for p in self.inspect()['Sources'] if p['Path'] == 'state/registry-test.bin')
        self.assertEqual(source['Status'], 'Прочитано')
        self.assertEqual((source['Keys'], source['Values']), (1, 1))
        self.assertIn('REG_BINARY', source['Text'])
        self.assertLess(len(source['Text']), 132000)

    def test_snapshot_path_cannot_read_outside_bundle(self):
        secret = 'OUTSIDE_RESOURCE_MUST_NOT_BE_READ'
        (self.temp / 'outside.reg').write_text(secret)
        self.config.write_text(self.config.read_text(encoding='utf-8').replace(
            '.ntbox/registry/base.reg', '../outside.reg'), encoding='utf-8')
        result = self.inspect()
        self.assertNotIn(secret, json.dumps(result))
        source = next(p for p in result['Sources'] if p['Path'] == '../outside.reg')
        self.assertEqual(source['Status'], 'Не прочитано')

    def test_large_utf8_preview_is_bounded_without_broken_final_character(self):
        (self.bundle / '.ntbox/registry/base.reg').write_text('я' * 90000, encoding='utf-8')
        source = next(p for p in self.inspect()['Sources'] if p['Path'].endswith('base.reg'))
        self.assertTrue(source['Truncated'])
        self.assertEqual(source['Status'], 'Прочитано')
        self.assertLess(len(source['Text']), 132000)

    def test_headless_export_does_not_overwrite_existing_file(self):
        output = self.temp / 'keep.json'
        output.write_bytes(b'preserve')
        result = subprocess.run([str(EXE), '--inspect', str(self.bundle), str(output)],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(output.read_bytes(), b'preserve')

    def test_window_render_with_initial_async_file_preview(self):
        output = self.temp / 'screenshots'
        result = subprocess.run([str(EXE), '--render', str(self.bundle), str(output)],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('top', 'settings', 'resources', 'data', 'files', 'bottom'):
            self.assertEqual((output / (name + '.png')).read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
        tabs = json.loads((output / 'tabs.json').read_text(encoding='utf-8'))
        self.assertEqual(tabs['titles'], ['Настройки бокса', 'Подготовленные ресурсы', 'Данные и журналы'])
        self.assertEqual(tabs['default_index'], 0)
        self.assertEqual(tabs['prepared_files'] + tabs['runtime_files'], len(self.inspect()['Files']))
        self.assertEqual(json.loads((output / 'inspection.json').read_text(encoding='utf-8'))['Root'], str(self.bundle))


if __name__ == '__main__':
    unittest.main()
