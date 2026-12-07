import struct
import unittest
from ntbox.registry import decode_reg, parse_reg


class RegistryImportTests(unittest.TestCase):
    def test_hives_and_views_stay_distinct(self):
        paths = ['HKEY_LOCAL_MACHINE\\Software\\Vendor',
                 'HKEY_CURRENT_USER\\Software\\Vendor',
                 'HKEY_LOCAL_MACHINE\\Software\\Wow6432Node\\Vendor',
                 'HKEY_CLASSES_ROOT\\CLSID\\{test}']
        result = parse_reg('\n'.join('[' + p + ']' for p in paths))
        self.assertEqual({k['path'] for k in result['keys']}, set(paths))

    def test_types_empty_and_continuation(self):
        text = ('[HKEY_CURRENT_USER\\Software\\Test]\n'
                '@="Привет"\n"dw"=dword:ffffffff\n'
                '"binary"=hex:00,ff,\\\n  12\n'
                '"qword"=hex(b):01,00,00,00,00,00,00,00\n'
                '"multi"=hex(7):00,00,00,00\n'
                '"expand"=hex(2):00,00\n"empty"=hex:\n'
                '"unknown"=hex(123):aa\n')
        vals = {v['name']: v for v in parse_reg(text)['keys'][0]['values']}
        self.assertEqual(bytes.fromhex(vals['']['data_hex']).decode('utf-16-le'), 'Привет\0')
        self.assertEqual(bytes.fromhex(vals['dw']['data_hex']), struct.pack('<I', 0xffffffff))
        self.assertEqual(vals['binary']['data_hex'], '00ff12')
        self.assertEqual(vals['qword']['type'], 11)
        self.assertEqual(vals['multi']['type'], 7)
        self.assertEqual(vals['expand']['type'], 2)
        self.assertEqual(vals['empty']['data_hex'], '')
        self.assertEqual(vals['unknown']['type'], 0x123)

    def test_quoted_equals_and_backslashes(self):
        vals = parse_reg('[HKEY_CURRENT_USER\\T]\n"a=b"="C:\\\\Test\\\\x"')['keys'][0]['values']
        self.assertEqual(vals[0]['name'], 'a=b')
        self.assertEqual(bytes.fromhex(vals[0]['data_hex']).decode('utf-16-le'), 'C:\\Test\\x\0')

    def test_invalid_data_fails_instead_of_becoming_empty_string(self):
        for value in ('hex:zz', 'hex:0', 'dword:100000000', '-', 'nonsense'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_reg('[HKEY_CURRENT_USER\\T]\n@=' + value)

    def test_conflicting_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            parse_reg('[HKEY_CURRENT_USER\\T]\n"x"=dword:1\n"X"=dword:2')

    def test_case_insensitive_duplicate_key(self):
        result = parse_reg('[HKEY_CURRENT_USER\\T]\n@="x"\n[HKEY_CURRENT_USER\\t]\n@="x"')
        self.assertEqual(len(result['keys']), 1)

    def test_encoding_and_bad_continuation(self):
        text = '[HKEY_CURRENT_USER\\Тест]'
        self.assertEqual(decode_reg(text.encode('utf-16')), text)
        self.assertEqual(decode_reg(text.encode('utf-8-sig')), text)
        with self.assertRaises(ValueError):
            parse_reg(text + '\n@=hex:00,\\')
