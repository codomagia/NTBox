import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ntbox.external_trace import REQUIRED, analyze, compare, identity, markdown


class ExternalTraceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def row(self, pid=12, path=r'C:\App\data.bin', operation='CreateFile', result='SUCCESS', detail=''):
        return ['12:01:02.123', 'demo.exe', str(pid), operation, path, result, detail]

    def write(self, name, rows, encoding='utf-8-sig'):
        target = self.root / name
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(REQUIRED)
        writer.writerows(rows)
        target.write_bytes(stream.getvalue().encode(encoding))
        return target

    def test_independent_comparison_aliases_results_and_preserves_evidence(self):
        a = self.write('a.csv', [self.row(path='C:\\App\\данные, x.bin', detail='Offset: 0, Length: 8'),
                                   self.row(operation='RegQueryValue', path=r'HKLM\Software\Demo\Path')])
        b = self.write('b.csv', [self.row(pid=88, path='E:\\Portable\\данные, x.bin', result='NAME NOT FOUND'),
                                   self.row(pid=88, operation='RegQueryValue', path=r'HKLM\Software\Demo\Path', result='ACCESS DENIED')])
        report = compare(analyze(a, [12], app_root=r'C:\App'), analyze(b, [88], app_root=r'E:\Portable'))
        self.assertEqual(len(report['differences']), 2)
        self.assertTrue(all(x['reason'] == 'baseline_success_without_portable_success' for x in report['differences']))
        self.assertEqual(report['baseline']['source']['sha256'], hashlib.sha256(a.read_bytes()).hexdigest())
        example = report['baseline']['resources'][0]['examples'][0]
        self.assertEqual(example['detail'], 'Offset: 0, Length: 8')
        self.assertEqual(example['line'], 2)
        self.assertFalse(report['exportable'])
        self.assertEqual(report['baseline']['capture_completeness'], 'unknown')

    def test_root_boundary_and_registry_views_are_never_merged(self):
        self.assertEqual(identity(r'C:\App2\x', r'C:\App'), r'c:\app2\x')
        path = self.write('reg.csv', [self.row(operation='RegOpenKey', path=r'HKLM\Software\Demo'),
                                      self.row(operation='RegOpenKey', path=r'HKLM\Software\WOW6432Node\Demo')])
        report = analyze(path, [12], app_root='HKLM')
        self.assertEqual(len(report['resources']), 2)
        self.assertTrue(all(x['identity'].startswith('hklm') for x in report['resources']))

    def test_encoding_pid_selection_and_non_resource_events(self):
        path = self.write('utf16.csv', [self.row(pid=0), self.row(pid=99),
                       self.row(operation='Process Start', path='', detail='Parent PID: 10'),
                       self.row(path=r'C:\тест\x', operation='Load Image')], 'utf-16')
        report = analyze(path, [12])
        self.assertEqual(report['selected_events'], 2)
        self.assertEqual({x['kind'] for x in report['resources']}, {'file', 'other'})
        self.assertFalse(report['analysis_incomplete'])
        self.assertTrue(analyze(path, [12, 40])['analysis_incomplete'])
        with self.assertRaises(ValueError):
            analyze(path, [])

    def test_malformed_csv_limits_and_unknown_status_are_explicit(self):
        path = self.write('bad.csv', [self.row(result='BUFFER OVERFLOW'), ['bad']])
        report = analyze(path, [12])
        self.assertTrue(report['analysis_incomplete'])
        self.assertEqual(report['resources'][0]['results'], {'BUFFER OVERFLOW': 1})
        report = analyze(path, [12], max_rows=1)
        self.assertIn('limit', report['issues'][0]['error'])
        wrong = self.root / 'wrong.csv'
        wrong.write_text('PID,Path\n12,C:\\x\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            analyze(wrong, [12])

    def test_baseline_only_and_portable_only_do_not_prove_missing_resource(self):
        a = analyze(self.write('a.csv', [self.row(path=r'C:\optional', result='NAME NOT FOUND')]), [12])
        b = analyze(self.write('b.csv', [self.row(path=r'C:\other')]), [12])
        report = compare(a, b)
        self.assertEqual({x['reason'] for x in report['differences']}, {'baseline_only', 'portable_only'})
        self.assertFalse(report['cause_proven'])
        self.assertTrue(all(x['decision'] == 'review' for x in report['differences']))

    def test_native_file_operations_from_procmon_apply_root_aliases(self):
        operations = ['QueryOpen', 'CreateFileMapping', 'SetDispositionInformationEx',
                      'QueryRemoteProtocolInformation', 'QueryStatInformation',
                      'QueryFullSizeInformationVolume', 'UnlockFileSingle',
                      'IRP_MJ_CLOSE', 'FASTIO_RELEASE_FOR_SECTION_SYNCHRONIZATION']
        a = analyze(self.write('a.csv', [self.row(operation=op) for op in operations]),
                    [12], app_root=r'C:\App')
        b = analyze(self.write('b.csv', [self.row(path=r'D:\Portable\data.bin', operation=op,
                                                 result='NAME NOT FOUND') for op in operations]),
                    [12], app_root=r'D:\Portable')
        report = compare(a, b)
        self.assertEqual(len(report['differences']), len(operations))
        self.assertTrue(all(x['kind'] == 'file' and x['identity'] == '${app}\\data.bin'
                            and x['reason'] == 'baseline_success_without_portable_success'
                            for x in report['differences']))

    def test_pid_reuse_names_are_flagged_and_markdown_is_escaped(self):
        row = self.row(path=r'C:\<x>|[y]')
        other = self.row()
        other[1] = 'another.exe'
        a = analyze(self.write('a.csv', [row, other]), [12])
        self.assertTrue(a['analysis_incomplete'])
        b = analyze(self.write('b.csv', [self.row()]), [12])
        self.assertIn('&lt;x&gt;\\|\\[y\\]', markdown(compare(a, b)))

    def test_cli_creates_reports_without_target_or_runtime_and_refuses_overwrite(self):
        a = self.write('a.csv', [self.row()])
        b = self.write('b.csv', [self.row(result='NAME NOT FOUND')])
        out = self.root / 'reports'
        command = [sys.executable, str(Path(__file__).resolve().parents[2] / 'src/management/tools/compare_external_trace.py'),
                   '--baseline', str(a), '--baseline-pid', '12', '--portable', str(b),
                   '--portable-pid', '12', '--output', str(out)]
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((out / 'comparison.json').read_text(encoding='utf-8'))
        self.assertEqual(len(report['differences']), 1)
        before = (out / 'comparison.json').read_bytes()
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
        self.assertEqual((out / 'comparison.json').read_bytes(), before)
