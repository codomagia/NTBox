import copy
import tempfile
from pathlib import Path
import unittest
from ntbox.paths import adapt, classify, materialize


class PathTests(unittest.TestCase):
    def setUp(self):
        self.policy = {'prefixes': [{'source': r'C:\Program Files (x86)\MELSOFT',
                                    'target': 'assets/payload/MELSOFT'}],
                       'system_components': {'grid.ocx': 'assets/payload/System/grid.ocx'},
                       'state_values': [{'key': r'HKEY_CURRENT_USER\App', 'name': '', 'target': 'state/documents'}],
                       'clear_history_keys': [r'HKEY_CURRENT_USER\Recent']}
        self.files = {p.casefold(): p for p in ['assets/payload/MELSOFT/a.dll',
                     'assets/payload/MELSOFT/run.exe', 'assets/payload/System/grid.ocx']}

    def test_relocation_preserves_icon_tail(self):
        result = classify(r'C:\Program Files (x86)\MELSOFT\a.dll, 103', self.policy, self.files)
        for root in (r'E:\Portable', r'F:\Перенесённая папка'):
            self.assertEqual(materialize(result['binding'], root), root + r'\assets\payload\MELSOFT\a.dll, 103')

    def test_quoted_command_tail(self):
        result = classify('"C:\\Program Files (x86)\\MELSOFT\\run.exe" /a "b c"', self.policy, self.files)
        self.assertEqual(materialize(result['binding'], r'D:\P'), '"D:\\P\\assets\\payload\\MELSOFT\\run.exe" /a "b c"')

    def test_case_insensitive_lookup(self):
        result = classify(r'c:\PROGRAM FILES (X86)\melsoft\A.DLL', self.policy, self.files)
        self.assertEqual(result['binding']['relative'], 'assets/payload/MELSOFT/a.dll')

    def test_missing_target_is_not_mapped(self):
        result = classify(r'C:\Program Files (x86)\MELSOFT\missing.dll', self.policy, self.files)
        self.assertEqual(result['status'], 'missing')
        self.assertNotIn('binding', result)

    def test_prefix_boundary_and_traversal(self):
        for path in (r'C:\Program Files (x86)\MELSOFT-other\a.dll',
                     r'C:\Program Files (x86)\MELSOFT\..\a.dll'):
            self.assertEqual(classify(path, self.policy, self.files)['status'], 'review')
        with self.assertRaises(ValueError):
            materialize({'relative': '../escape'}, r'D:\Portable')

    def test_windows_ocx_is_explicit_and_os_dll_stays_host(self):
        self.assertEqual(classify(r'C:\Windows\SysWOW64\grid.ocx', self.policy, self.files)['status'], 'mapped')
        self.assertEqual(classify(r'C:\Windows\SysWOW64\kernel32.dll', self.policy, self.files)['status'], 'host')

    def test_state_history_and_source_unchanged(self):
        def value(name, text):
            return {'name': name, 'type': 1, 'data_hex': (text + '\0').encode('utf-16-le').hex()}
        snapshot = {'keys': [
            {'path': r'HKEY_CURRENT_USER\App', 'values': [value('', r'D:\Old')]},
            {'path': r'HKEY_CURRENT_USER\Recent', 'values': [value('File1', r'E:\Old.gxw')]},
        ]}
        original = copy.deepcopy(snapshot)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'assets/payload').mkdir(parents=True)
            overlay, findings = adapt(snapshot, self.policy, root)
        self.assertEqual(snapshot, original)
        self.assertEqual(findings, [])
        self.assertEqual(overlay['patches'][1]['action'], 'delete-value')
        self.assertEqual(materialize(overlay['patches'][0]['binding'], r'F:\P'), 'F:\\P\\state\\documents\\')

    def test_directory_trailing_separator(self):
        files = {'assets/payload/melsoft': 'assets/payload/MELSOFT'}
        result = classify('C:\\Program Files (x86)\\MELSOFT\\', self.policy, files)
        self.assertEqual(materialize(result['binding'], r'F:\P'), 'F:\\P\\assets\\payload\\MELSOFT\\')

    def test_payload_root_directory_value_relocates_without_changing_snapshot(self):
        snapshot={'keys':[{'path':r'HKEY_CURRENT_USER\App','values':[
            {'name':'InstallPath','type':1,'data_hex':('C:\\Installed\\\0').encode('utf-16le').hex()}]}]}
        original=copy.deepcopy(snapshot)
        policy=dict(prefixes=[dict(source=r'C:\Installed',target='App')],system_components={},state_values=[],clear_history_keys=[])
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);payload=root/'App';payload.mkdir()
            overlay,findings=adapt(snapshot,policy,root,payload)
        self.assertEqual(snapshot,original)
        self.assertEqual(findings[0]['status'],'mapped')
        self.assertEqual(materialize(overlay['patches'][0]['binding'],r'F:\Portable'),'F:\\Portable\\App\\')

    def test_local_file_uri_relocates_and_encodes_root(self):
        result=classify('file:///C:/Program%20Files%20(x86)/MELSOFT/a.dll',self.policy,self.files)
        self.assertEqual(result['status'],'mapped')
        self.assertEqual(materialize(result['binding'],r'F:\Папка %'),
            'file:///F:/%D0%9F%D0%B0%D0%BF%D0%BA%D0%B0%20%25/assets/payload/MELSOFT/a.dll')
        for uri in ('file://remote/C:/Program%20Files%20(x86)/MELSOFT/a.dll',
                    'file:///C:/Program%20Files%20(x86)/MELSOFT/a.dll?query',
                    'file:///C:/Program%20Files%20(x86)/MELSOFT/../a.dll'):
            self.assertEqual(classify(uri,self.policy,self.files)['status'],'review')
