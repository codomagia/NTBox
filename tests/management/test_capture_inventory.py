import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ntbox.bundle import initialize
from ntbox.capture_inventory import analyze,file_identity,markdown,rebase


class CaptureInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def event(self,kind='registry',**changes):
        e=dict(version=1,event=kind,mode='capture',api='RegQueryValueExW',pid=10,tid=11,
            key='HKEY_CURRENT_USER\\Software\\Example',value='',view=32,route='host',
            result=dict(domain='win32',success=True,code=0))
        e.update(changes); return e

    def log(self,records,name='registry-1.jsonl'):
        p=self.root/name; p.write_text(''.join(json.dumps(e)+'\n' for e in records),encoding='utf-8'); return p

    def test_rebase_verifies_relative_archived_sources_without_modifying_them(self):
        path=self.log([self.event()]);original=path.read_bytes();report=analyze([path])
        report['sources'][0]['path']=path.name
        archive=self.root/'archived.json';archive.write_text(json.dumps(report),encoding='utf-8');raw=archive.read_bytes()
        output=self.root/'rebased.json';rebase(archive,self.root,output)
        rebased=json.loads(output.read_bytes());self.assertEqual(rebased,analyze([path.resolve()]))
        self.assertEqual(archive.read_bytes(),raw);self.assertEqual(path.read_bytes(),original)
        self.assertTrue(output.with_suffix('.sources.json').is_file())
        path.write_bytes(original+b'\n')
        with self.assertRaisesRegex(ValueError,'bytes changed'):rebase(archive,self.root,self.root/'changed.json')
        self.assertFalse((self.root/'changed.json').exists())

    def test_rebase_refuses_source_path_escape(self):
        path=self.log([self.event()]);report=analyze([path]);report['sources'][0]['path']='../outside.jsonl'
        archive=self.root/'archived.json';archive.write_text(json.dumps(report),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'escapes'):rebase(archive,self.root,self.root/'no.json')

    def test_registry_hives_views_default_and_metadata_are_not_merged(self):
        records=[self.event(type=7,bytes=20),self.event(value=None),self.event(view=64),
            self.event(key='HKEY_LOCAL_MACHINE\\Software\\Example'),
            self.event(key='HKEY_CLASSES_ROOT\\Software\\Example'),self.event(value='Name'),
            self.event(value='name',type=1),self.event(result=dict(domain='win32',success=False,code=2))]
        p=self.log(records); report=analyze([p]); rows=report['resources']
        self.assertEqual(len(rows),6); self.assertEqual(report['events'],8)
        self.assertFalse(report['trace_incomplete'])
        default=next(r for r in rows if r['key'].startswith('HKEY_CURRENT_USER') and r['value']=='' and r['view']==32)
        self.assertEqual((default['successes'],default['failures']),(1,1))
        self.assertEqual(default['evidence'][0]['type'],7)
        self.assertEqual(default['evidence'][0]['bytes'],20)
        self.assertEqual(report['sources'][0]['sha256'],hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertTrue(all(r['decision']=='review' and r['ownership']=='unclassified' for r in rows))

    def test_native_and_win32_files_merge_without_losing_raw_evidence(self):
        e=self.event('file',api='CreateFileW',paths=[dict(requested='C:\\App\\x',resolved='C:\\App\\x',route='direct')])
        native=self.event('file',api='NtOpenFile',result=dict(domain='ntstatus',success=True,code=0),
            paths=[dict(requested='x',resolved=None,root_path='\\\\?\\C:\\APP',root_handle='123',route='direct')])
        pattern=self.event('file',api='FindFirstFileW',paths=[dict(requested='C:\\App\\*',resolved='C:\\App\\*',route='direct')])
        report=analyze([self.log([e,native,pattern])]); rows=report['resources']
        self.assertEqual(len(rows),2)
        literal=next(r for r in rows if not r['pattern'])
        self.assertEqual(literal['successes'],2)
        self.assertEqual(literal['evidence'][1]['paths'][0]['root_path'],'\\\\?\\C:\\APP')
        self.assertTrue(any(r['pattern'] for r in rows))
        for text in ('\\Device\\HarddiskVolume1\\x','relative','C:relative','C:\\x:stream','\\\\.\\PIPE\\x'):
            self.assertIsNone(file_identity(text))

    def test_com_iids_and_hresult_remain_evidence(self):
        cls='{B1B2586D-9D61-49CD-8E22-6EF8D055A409}'; iid='{00000000-0000-0000-C000-000000000046}'
        first=self.event('com',api='CoCreateInstance',clsid=cls,iid=iid,flags=1,result=dict(domain='hresult',success=False,code=0x80040154))
        second=dict(first,api='CoGetClassObject',result=dict(domain='hresult',success=True,code=0))
        report=analyze([self.log([first,second],'com-1.jsonl')]); row=report['resources'][0]
        self.assertEqual((row['successes'],row['failures']),(1,1))
        self.assertEqual(row['clsid'],cls); self.assertEqual(row['evidence'][0]['iid'],iid)

    def test_unknown_handles_do_not_merge_across_processes(self):
        report=analyze([self.log([self.event(key=None,view=0,route='unknown',handle='10'),
            self.event(key=None,view=0,route='unknown',handle='10',pid=20),
            self.event(key=None,view=0,route='unknown',handle='10')])])
        self.assertEqual(len(report['resources']),3)
        self.assertTrue(all(not r['identity_complete'] for r in report['resources']))

    def test_mixed_modes_malformed_events_and_limits_are_explicit(self):
        p=self.log([self.event(mode='portable'),dict(version=1,event='limit',pid=10),self.event()])
        with p.open('ab') as stream: stream.write(b'\xff\n'+json.dumps(self.event()).encode())
        report=analyze([p]); self.assertTrue(report['trace_incomplete'])
        self.assertEqual(len(report['limits']),1); self.assertEqual(len(report['issues']),3)
        self.assertEqual(report['events'],2); self.assertIn('неполон',markdown(report))
        self.assertTrue(analyze([])['trace_incomplete'])

    def test_invalid_multi_path_event_is_not_partially_inserted(self):
        e=self.event('file',api='CopyFileW',paths=[dict(requested='C:\\x',resolved='C:\\x',route='direct'),
            dict(requested='C:\\y',resolved='C:\\z',route='redirect')])
        report=analyze([self.log([e])]); self.assertFalse(report['resources']); self.assertTrue(report['issues'])

    def test_empty_child_sinks_are_not_corrupt_logs(self):
        active=self.log([self.event()]); empty=self.root/'com-child.jsonl'; empty.write_bytes(b'')
        report=analyze([active,empty]); self.assertFalse(report['trace_incomplete'])
        self.assertEqual(len(report['empty_sources']),1)
        self.assertTrue(analyze([empty])['trace_incomplete'])

    def test_inconsistent_status_is_not_a_successful_observation(self):
        e=self.event(result=dict(domain='win32',success=True,code=5))
        report=analyze([self.log([e])]); self.assertFalse(report['resources']); self.assertTrue(report['issues'])

    def test_cli_preserves_reports_and_does_not_read_host_resources(self):
        (self.root/'app.exe').write_bytes(b'not executable')
        config=initialize(self.root,'app.exe','inventory-test',mode='capture')
        logs=self.root/'.ntbox/logs'; logs.mkdir()
        p=logs/'registry-1.jsonl'; p.write_text(json.dumps(self.event())+'\n',encoding='utf-8')
        tool=Path(__file__).resolve().parents[2]/'src/management/tools/capture_inventory.py'
        args=[sys.executable,str(tool),'--config',str(config)]
        result=subprocess.run(args,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        target=self.root/'.ntbox/reports/capture-inventory.json'; before=target.read_bytes()
        self.assertEqual(json.loads(before)['events'],1)
        self.assertEqual(subprocess.run(args,capture_output=True).returncode,2)
        self.assertEqual(target.read_bytes(),before)
        self.assertEqual(p.read_text(encoding='utf-8'),json.dumps(self.event())+'\n')
