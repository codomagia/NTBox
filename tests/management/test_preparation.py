"""Synthetic preparation cycles: no installer, registry mutation or target application."""
import copy
import csv
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from ntbox.preparation import Preparation, take_snapshot, changed_resources, save, defaults, file_signature, collect_file
from ntbox.project_identity import new_record, write_new

ROOT = Path(__file__).resolve().parents[2]


def registry(scopes, label, value=None):
    roots = []
    for scope in scopes:
        keys = [] if value is None else [dict(path=scope['hive'] + '\\' + scope['subkey'], values=[dict(name='State', type=3, data_hex=value)])]
        roots.append(dict(scope=scope, keys=keys))
    return dict(format='ntbox-physical-registry-snapshot', version=1, label=label, roots=roots, issues=[], complete=True)


@unittest.skipUnless(os.name == 'nt', 'Windows preparation lock and paths')
class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='NTBox wizard ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / 'Lab' / 'fixture'; self.project.mkdir(parents=True)
        write_new(self.project / 'project.json', new_record('Новый проект'), portable=False)
        self.host = self.root / 'Host'; self.host.mkdir()
        self.scope = dict(file_roots=[str(self.host)], registry_scopes=[dict(hive='HKEY_CURRENT_USER', subkey=r'Software\WizardFixture', view=64)])
        self.prep = Preparation(self.project)
        self.value = None
        self.sample = lambda scope, exclusions: take_snapshot(scope, exclusions, reader=lambda s, l: registry(s, l, self.value))
        self.state = self.prep.run('status')
        self.call('configure', name='', installer='', scope=self.scope)

    def call(self, operation, **request):
        self.state = self.prep.run(operation, dict(revision=self.state['revision'], **request), sampler=self.sample)
        return self.state

    def install(self):
        self.call('before'); self.call('installed')
        self.app = self.host / 'Application'; self.app.mkdir()
        (self.app / 'readme.txt').write_bytes(b'initial data')
        self.value = 'ff0001'
        self.call('after')

    def choice(self, row, collect, virtualize):
        self.call('selection', choices=[dict(id=row['id'], collect=collect, virtualize=virtualize)], name='Synthetic wizard')

    def test_gates_restart_scope_and_revision(self):
        with self.assertRaisesRegex(ValueError, 'Предыдущий'):
            self.call('after')
        self.call('before')
        self.assertEqual(self.state['maximum_step'], 1)
        self.assertEqual(Preparation(self.project).run('status')['revision'], self.state['revision'])
        with self.assertRaisesRegex(ValueError, 'зафиксированы'):
            self.call('configure', scope=self.scope)
        with self.assertRaisesRegex(ValueError, 'изменён'):
            self.prep.run('installed', dict(revision=0))
        with self.assertRaisesRegex(ValueError, 'снимок|Предыдущий'):
            self.call('before')

    def test_status_is_read_only_and_navigation_is_persisted(self):
        other = self.root / 'Lab/other'; other.mkdir()
        write_new(other / 'project.json', new_record('Read only'), portable=False)
        Preparation(other).run('status')
        self.assertEqual([p.name for p in other.iterdir()], ['project.json'])
        self.install()
        self.call('navigate', step=3)
        self.assertEqual(Preparation(self.project).run('status')['step'], 3)
        with self.assertRaisesRegex(ValueError, 'недоступен'):
            self.call('navigate', step=5)

    def test_two_independent_flags_and_raw_registry_bytes(self):
        self.install()
        self.assertEqual(len(self.state['resources']), 2)
        folder, reg = self.state['resources']
        self.assertTrue(all(not r['collect'] and not r['virtualize'] for r in self.state['resources']))
        self.choice(folder, True, False)
        self.choice(reg, False, True)
        rows = self.prep.run('status')['resources']
        self.assertTrue(rows[0]['collect']); self.assertFalse(rows[0]['virtualize'])
        self.assertFalse(rows[1]['collect']); self.assertTrue(rows[1]['virtualize'])
        self.assertEqual(rows[1]['after']['values'][0]['data_hex'], 'ff0001')
        self.assertEqual(rows[1]['view'], 64)

    def test_runtime_keeps_installation_evidence_and_decisions(self):
        self.install(); row = self.state['resources'][0]
        self.choice(row, True, True)
        original = copy.deepcopy(self.state['resources'][0]['after'])
        (self.app / 'readme.txt').write_bytes(b'changed during work')
        (self.host / 'Unchanged.txt').write_text('runtime created')
        self.call('runtime')
        row = self.state['resources'][0]
        self.assertEqual(row['after'], original)
        self.assertEqual(row['snapshots_text'], 'Создано')
        self.assertEqual(row['runtime_action'], 'modified')
        self.assertTrue(row['collect']); self.assertTrue(row['virtualize'])
        self.assertNotEqual(row['members'], row['runtime_members'])
        count = len(self.state['resources']); self.call('runtime')
        self.assertEqual(len(self.state['resources']), count)

    def test_trace_does_not_add_read_only_candidates_or_guess_registry_view(self):
        self.install()
        trace = self.root / 'trace.csv'
        with trace.open('w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            writer.writerow(['Time of Day', 'Process Name', 'PID', 'Operation', 'Path', 'Result', 'Detail'])
            writer.writerow(['1', 'fixture.exe', '42', 'ReadFile', str(self.app / 'readme.txt'), 'SUCCESS', ''])
            writer.writerow(['2', 'fixture.exe', '42', 'WriteFile', str(self.app / 'readme.txt'), 'ACCESS DENIED', ''])
            writer.writerow(['3', 'fixture.exe', '42', 'ReadFile', 'C:\\Windows\\unchanged.dll', 'SUCCESS', ''])
            writer.writerow(['4', 'fixture.exe', '42', 'RegSetValue', 'HKCU\\Software\\WizardFixture', 'SUCCESS', ''])
        count = len(self.state['resources'])
        self.call('trace-import', path=str(trace), pids=[42])
        self.assertEqual(len(self.state['resources']), count)
        self.assertEqual(self.state['resources'][0]['trace'], ['Чтение'])
        self.assertEqual(self.state['resources'][1]['trace'], [])
        self.assertEqual(self.state['resources'][0]['snapshot_action'], 'created')
        self.call('trace-import', path=str(trace), pids=[42])
        self.assertEqual(len(self.state['traces']), 1)

    def test_saved_snapshot_tamper_rejected(self):
        self.call('before'); record = self.state['snapshots']['before']
        (self.prep.folder / record['file']).write_text('{}')
        self.call('installed')
        with self.assertRaisesRegex(ValueError, 'hash'):
            self.call('after')

    def test_empty_key_and_wow64_are_distinct(self):
        scope = copy.deepcopy(self.scope); scope['registry_scopes'].append(dict(scope['registry_scopes'][0], view=32))
        before = take_snapshot(scope, [], reader=lambda s, l: registry(s, l))
        after = take_snapshot(scope, [], reader=lambda s, l: registry(s, l, ''))
        rows = changed_resources(before, after)
        self.assertEqual({r['view'] for r in rows}, {32, 64})
        self.assertEqual(len({r['id'] for r in rows}), 2)

    def test_real_packager_fresh_output_identity_and_no_studio(self):
        native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        if not native.is_file():
            self.skipTest('Native fixture build required')
        self.install()
        (self.app / 'empty/nested').mkdir(parents=True)
        shutil.copyfile(native, self.app / 'main.exe')
        self.call('runtime')
        folder = self.state['resources'][0]; self.choice(folder, True, True)
        destination = self.root / 'Portables' / 'Fixture'
        self.call('build', executable=str(self.app / 'main.exe'), destination=str(destination), architecture='x64')
        self.assertTrue((destination / 'Start.exe').is_file())
        self.assertTrue((destination / 'App/main.exe').is_file())
        self.assertTrue((destination / 'App/empty/nested').is_dir())
        self.assertFalse((destination / 'preparation').exists())
        self.assertFalse((destination / 'python').exists())
        output_id = json.loads((destination / '.ntbox/project.json').read_text())
        self.assertEqual(output_id['project_id'], self.prep.identity['project_id'])
        self.assertFalse(self.state['output']['portability_validated'])
        with self.assertRaisesRegex(ValueError, 'завершён'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(destination))

    def test_changed_source_aborts_before_publication(self):
        self.install(); folder = self.state['resources'][0]; self.choice(folder, True, False)
        (self.app / 'readme.txt').write_text('changed later')
        with self.assertRaisesRegex(ValueError, 'EXE запуска'):
            self.call('build', executable=str(self.app / 'missing.exe'), destination=str(self.root / 'Output'))
        self.assertFalse((self.root / 'Output').exists())

    def test_changed_bytes_and_selected_coverage_failure_block_publication(self):
        self.install()
        native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        shutil.copyfile(native, self.app / 'main.exe'); self.call('runtime')
        folder = self.state['resources'][0]; self.choice(folder, True, False)
        (self.app / 'readme.txt').write_text('modified after verified snapshot')
        with self.assertRaisesRegex(ValueError, 'изменился после снимка'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Blocked'))
        self.assertFalse((self.root / 'Blocked').exists())
        self.call('runtime')
        record = self.state['snapshots']['before']; file = self.prep.folder / record['file']
        snapshot = json.loads(file.read_text()); snapshot['complete'] = False
        snapshot['issues'].append(dict(path=str(self.app), error='synthetic access failure'))
        save(file, snapshot)
        from ntbox.capture_export import digest
        self.state['snapshots']['before']['sha256'] = digest(file)
        save(self.prep.path, self.state)
        with self.assertRaisesRegex(ValueError, 'прочитана не полностью'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Blocked'))
        self.assertFalse((self.root / 'Blocked').exists())

    def test_unrelated_coverage_issue_is_reported_without_blocking_selected_subtree(self):
        self.install()
        native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        shutil.copyfile(native, self.app / 'main.exe'); self.call('runtime')
        self.choice(self.state['resources'][0], True, False)
        record = self.state['snapshots']['before']; file = self.prep.folder / record['file']
        snapshot = json.loads(file.read_text()); snapshot['complete'] = False
        snapshot['issues'].append(dict(path=str(self.root / 'Unrelated'), error='synthetic access failure'))
        save(file, snapshot)
        from ntbox.capture_export import digest
        self.state['snapshots']['before'].update(sha256=digest(file), complete=False)
        save(self.prep.path, self.state)
        self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Output'))
        self.assertFalse(self.state['output']['snapshot_coverage_complete'])

    def test_unknown_selection_and_architecture_are_rejected(self):
        self.install()
        with self.assertRaises(KeyError):
            self.call('selection', choices=[dict(id='unknown',collect=True,virtualize=True)])
        native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        shutil.copyfile(native, self.app / 'main.exe'); self.call('runtime')
        self.choice(self.state['resources'][0], True, False)
        with self.assertRaisesRegex(ValueError, 'архитектура'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Output'), architecture='x86')

    def test_snapshot_never_reads_file_content_and_detects_metadata_changes(self):
        path = self.host / 'data.bin'; path.write_bytes(b'abc')
        with mock.patch('ntbox.preparation.digest', side_effect=AssertionError('File hashing forbidden in snapshot')):
            with mock.patch('builtins.open', side_effect=AssertionError('File opening forbidden in snapshot')):
                before = self.sample(self.scope, [])
        self.assertFalse(before['file_content_read']); self.assertEqual(before['version'], 2)
        record = before['files'][str(path).casefold()]
        self.assertNotIn('sha256', record)
        os.utime(path, ns=(path.stat().st_atime_ns, record['mtime_ns'] + 2000000000))
        after = self.sample(self.scope, [])
        self.assertEqual(changed_resources(before, after)[0]['snapshot_action'], 'modified')
        self.assertNotEqual(file_signature(record), file_signature(dict(record, attributes=record['attributes'] ^ 2)))

    def test_same_size_and_restored_time_limit_is_explicit(self):
        path = self.host / 'data.bin'; path.write_bytes(b'abc')
        before = self.sample(self.scope, []); mtime = path.stat().st_mtime_ns
        path.write_bytes(b'xyz'); os.utime(path, ns=(path.stat().st_atime_ns, mtime))
        after = self.sample(self.scope, [])
        self.assertEqual(changed_resources(before, after), [])
        output = self.root / 'collected.bin'
        result = collect_file(path, output, after['files'][str(path).casefold()])
        import hashlib
        self.assertEqual(result['sha256'], hashlib.sha256(b'xyz').hexdigest())
        self.assertEqual(output.read_bytes(), b'xyz')

    def test_collection_detects_corrupted_copy(self):
        path = self.host / 'data.bin'; path.write_bytes(b'abc')
        record = self.sample(self.scope, [])['files'][str(path).casefold()]
        with mock.patch('ntbox.preparation.digest', return_value='bad-copy-hash'):
            with self.assertRaisesRegex(ValueError, 'Контрольная сумма'):
                collect_file(path, self.root / 'collected.bin', record)

    def test_scan_presets_same_method_but_distinct_scope_and_frozen_choice(self):
        self.assertFalse(self.state['expanded_scan'])
        with mock.patch('ntbox.preparation.fixed_drives', return_value=['C:\\','E:\\']):
            self.assertEqual(defaults(True)['file_roots'], ['C:\\','E:\\'])
            self.assertTrue(all(s['subkey'] == '' for s in defaults(True)['registry_scopes']))
        self.call('configure', expanded_scan=True, scope=self.scope)
        self.call('before')
        self.assertTrue(Preparation(self.project).run('status')['expanded_scan'])
        self.assertFalse(self.prep.snapshot(self.state, 'before')['file_content_read'])
        with self.assertRaisesRegex(ValueError, 'зафиксированы'):
            self.call('configure', expanded_scan=False)

    def test_new_files_after_snapshot_cannot_be_silently_omitted(self):
        self.install(); native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        shutil.copyfile(native, self.app / 'main.exe'); self.call('runtime')
        self.choice(self.state['resources'][0], True, False)
        (self.app / 'new-between-snapshot-and-build.txt').write_text('do not omit')
        with self.assertRaisesRegex(ValueError, 'Состав папки изменился'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Output'))
        self.assertFalse((self.root / 'Output').exists())

    def test_new_empty_directories_after_snapshot_are_detected(self):
        self.install(); native = ROOT / 'artifacts/runtime/native-zig/x64/registry_app.exe'
        shutil.copyfile(native, self.app / 'main.exe'); self.call('runtime')
        self.choice(self.state['resources'][0], True, False)
        (self.app / 'new-empty-directory').mkdir()
        with self.assertRaisesRegex(ValueError, 'Состав папки изменился'):
            self.call('build', executable=str(self.app / 'main.exe'), destination=str(self.root / 'Output'))

    def test_old_workflow_is_not_silently_mixed_with_metadata_snapshots(self):
        old = dict(self.prep.read(), version=1)
        save(self.prep.path, old); original = self.prep.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'текущего формата'):
            self.prep.run('status')
        self.assertEqual(self.prep.path.read_bytes(), original)

    def test_expanded_user_hive_remains_evidence_without_fake_runtime_support(self):
        from ntbox.preparation import annotate
        row = dict(id='test',kind='registry',path=r'HKEY_USERS\S-1-5-18\Software\Fixture',view=64,
                   before=None,after=dict(values=[]),members=[],snapshot_action='created',runtime_action=None,trace=[])
        self.assertFalse(annotate([row])[0]['supported'])


if __name__ == '__main__':
    unittest.main()
