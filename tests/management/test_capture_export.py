import ctypes as c
import ctypes.wintypes as w
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
import uuid
import winreg
from unittest.mock import patch
from ntbox.capture_inventory import analyze
from ntbox.capture_export import export,select,policy_rules,HostRegistry,digest
from ntbox.registry import parse_reg,decode_reg


class CaptureExportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); self.source=self.root/'source'; self.source.mkdir()
        self.key='Software\\NTBoxExport_'+uuid.uuid4().hex
        self.full='HKEY_CURRENT_USER\\'+self.key
        self.policy=dict(version=1,registry=[],files=[],com=[])

    def event(self,kind='registry',**changes):
        e=dict(version=1,mode='capture',event=kind,pid=1,api='RegQueryValueExW',key=self.full,
            value='',view=64,route='host',result=dict(domain='win32',success=True,code=0))
        e.update(changes); return e

    def inventory(self,records):
        p=self.root/'registry-1.jsonl'; p.write_text(''.join(json.dumps(e)+'\n' for e in records),encoding='utf-8')
        self.report=analyze([p]); self.inv=self.root/'inventory.json'
        self.inv.write_text(json.dumps(self.report),encoding='utf-8')

    def run_export(self,name='export'):
        self.selection=self.root/'selection.json'; self.selection.write_text(json.dumps(self.policy),encoding='utf-8')
        return export(self.inv,self.selection,self.root/name)

    def registry_rule(self,view=64,**changes):
        return dict(dict(key_prefix=self.full,view=view,action='include',reason='Fixture-owned resource'),**changes)

    def file_rule(self,path,action='include'):
        return dict(path_prefix=str(path),action=action,reason='Fixture files')

    def test_real_registry_raw_types_bytes_views_and_empty_key(self):
        h=winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,self.key,0,winreg.KEY_ALL_ACCESS)
        self.addCleanup(h.Close)
        def cleanup():
            for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
                try: winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER,self.key,view,0)
                except FileNotFoundError: pass
        self.addCleanup(cleanup)
        api=c.WinDLL('advapi32'); api.RegSetValueExW.argtypes=[w.HKEY,w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD]
        values={'':(3,b'\0\xff'), 'dword':(4,b'\x78\x56\x34\x12'),
            'expand':(2,'%TEMP%\0'.encode('utf-16le')), 'odd-string':(1,b'A\0B'),
            'multi':(7,'one\0two\0\0'.encode('utf-16le')), 'none':(0,b'')}
        for name,(kind,data) in values.items():
            self.assertEqual(api.RegSetValueExW(int(h),name,0,kind,c.create_string_buffer(data),len(data)),0)
        reader=HostRegistry()
        for name,expected in values.items(): self.assertEqual(reader.read(self.full,64,name),expected)
        records=[self.event(value=name,view=view) for view in (32,64) for name in values]+[self.event(value=None)]
        self.inventory(records); self.policy['registry']=[self.registry_rule(32),self.registry_rule(64)]
        result=self.run_export(); self.assertEqual(result['status'],'complete')
        for view in (32,64):
            snapshot=json.loads((self.root/'export'/f'registry-{view}.json').read_text(encoding='utf-8'))
            self.assertEqual(snapshot['view'],view)
            found={v['name']:(v['type'],bytes.fromhex(v['data_hex'])) for v in snapshot['keys'][0]['values']}
            self.assertEqual(found,values)
            reg=parse_reg(decode_reg((self.root/'export'/f'registry-{view}.reg').read_bytes()))
            self.assertEqual({v['name']:(v['type'],bytes.fromhex(v['data_hex'])) for v in reg['keys'][0]['values']},values)
        self.assertFalse((self.root/'export/INCOMPLETE').exists())
        self.assertEqual(reader.read(self.full,64,'odd-string'),values['odd-string'])

    def test_file_prefix_exclusion_and_nonrecursive_directory(self):
        private=self.source/'private'; private.mkdir()
        file=self.source/'data.bin'; file.write_bytes(b'\x00\xff\x01')
        secret=private/'secret'; secret.write_bytes(b'not selected')
        sibling=self.root/'source-extra'; sibling.mkdir(); other=sibling/'other'; other.write_bytes(b'not selected')
        records=[self.event('file',api='CreateFileW',paths=[dict(requested=str(p),resolved=str(p),route='direct')])
            for p in (file,secret,other,self.source)]
        self.inventory(records)
        self.policy['files']=[self.file_rule(self.source),self.file_rule(private,'exclude')]
        plan=select(self.report,self.policy)
        self.assertEqual([p['decision'] for p in plan].count('include'),2)
        result=self.run_export(); self.assertEqual(result['status'],'complete')
        copied=[p.read_bytes() for p in (self.root/'export/files').iterdir()]
        self.assertEqual(copied,[b'\x00\xff\x01'])
        self.assertTrue(all(not list(p.iterdir()) for p in (self.root/'export/directories').iterdir()))
        self.assertEqual(secret.read_bytes(),b'not selected')

    def test_evidence_tamper_is_rejected_before_output(self):
        self.inventory([self.event()]); self.policy['registry']=[self.registry_rule()]
        with (self.root/'registry-1.jsonl').open('a',encoding='utf-8') as stream: stream.write('{}\n')
        with self.assertRaisesRegex(ValueError,'changed'): self.run_export()
        self.assertFalse((self.root/'export').exists())

    def test_inventory_edits_and_duplicate_rules_are_rejected(self):
        self.inventory([self.event()]); self.policy['registry']=[self.registry_rule(),self.registry_rule()]
        with self.assertRaisesRegex(ValueError,'Duplicate'): policy_rules(self.policy)
        obj=json.loads(self.inv.read_text(encoding='utf-8')); obj['resources'][0]['key']='HKEY_LOCAL_MACHINE\\Other'
        self.inv.write_text(json.dumps(obj),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'changed'): self.run_export()

    def test_failed_hkcr_com_and_pattern_are_not_silently_exported(self):
        cls='{B1B2586D-9D61-49CD-8E22-6EF8D055A409}'
        self.inventory([self.event(key='HKEY_CLASSES_ROOT\\CLSID\\'+cls),
            self.event(result=dict(domain='win32',success=False,code=2)),
            self.event('file',api='FindFirstFileW',paths=[dict(requested=str(self.source/'*'),resolved=str(self.source/'*'),route='direct')]),
            self.event('com',api='CoCreateInstance',clsid=cls,iid='{00000000-0000-0000-C000-000000000046}',flags=1,
                result=dict(domain='hresult',success=True,code=0))])
        self.policy['registry']=[self.registry_rule(),dict(key_prefix='HKEY_CLASSES_ROOT\\CLSID',view=64,action='include',reason='Review COM')]
        self.policy['files']=[self.file_rule(self.source)]
        self.policy['com']=[dict(clsid=cls,action='include',reason='Review COM')]
        with patch.object(HostRegistry,'read',side_effect=AssertionError('Must not read blocked resources')):
            result=self.run_export()
        self.assertEqual(result['status'],'partial'); self.assertTrue((self.root/'export/INCOMPLETE').exists())
        self.assertEqual(sum(r['status']=='failed' for r in result['results']),4)

    def test_missing_file_keeps_partial_export_and_existing_destination(self):
        file=self.source/'gone'; file.write_bytes(b'x')
        self.inventory([self.event('file',api='CreateFileW',paths=[dict(requested=str(file),resolved=str(file),route='direct')])])
        self.policy['files']=[self.file_rule(self.source)]; file.unlink()
        result=self.run_export(); self.assertEqual(result['status'],'partial')
        before=(self.root/'export/manifest.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'already exists'): self.run_export()
        self.assertEqual((self.root/'export/manifest.json').read_bytes(),before)

    def test_changed_source_is_not_reported_as_a_complete_copy(self):
        file=self.source/'changing'; file.write_bytes(b'old')
        self.inventory([self.event('file',api='CreateFileW',paths=[dict(requested=str(file),resolved=str(file),route='direct')])])
        self.policy['files']=[self.file_rule(self.source)]
        changed=False
        def change_after_first_read(path):
            nonlocal changed
            result=digest(path)
            if path==file and not changed:
                changed=True; file.write_bytes(b'new')
            return result
        with patch('ntbox.capture_export.digest',side_effect=change_after_first_read): result=self.run_export()
        self.assertEqual(result['status'],'partial')
        self.assertIn('changed',next(r['error'] for r in result['results'] if r['status']=='failed'))

    def test_incomplete_trace_and_empty_selection_never_create_destination(self):
        self.inventory([self.event()])
        with self.assertRaisesRegex(ValueError,'No resources'): self.run_export()
        self.assertFalse((self.root/'export').exists())
        self.inventory([dict(version=1,event='limit',pid=1),self.event()])
        with self.assertRaisesRegex(ValueError,'Incomplete'): self.run_export()

    def test_symlink_source_is_rejected_without_following_it(self):
        original=self.source/'original'; original.mkdir(); (original/'data').write_bytes(b'outside')
        link=self.source/'link'
        result=subprocess.run(['powershell','-NoProfile','-Command',
            "New-Item -ItemType Junction -Path 'link' -Target 'original' -ErrorAction Stop | Out-Null"],cwd=self.source,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        try:
            self.inventory([self.event('file',api='CreateFileW',paths=[dict(requested=str(link/'data'),resolved=str(link/'data'),route='direct')])])
            self.policy['files']=[self.file_rule(self.source)]
            result=self.run_export(); self.assertEqual(result['status'],'partial')
            self.assertIn('Reparse',next(r['error'] for r in result['results'] if r['status']=='failed'))
            self.assertEqual((original/'data').read_bytes(),b'outside')
        finally: link.rmdir()  # Remove only this fixture's junction, never its target tree.

    def test_cli_preview_then_export_and_refuse_overwrite(self):
        file=self.source/'data'; file.write_bytes(b'fixture')
        self.inventory([self.event('file',api='CreateFileW',paths=[dict(requested=str(file),resolved=str(file),route='direct')])])
        self.policy['files']=[self.file_rule(self.source)]
        policy=self.root/'selection.json'; policy.write_text(json.dumps(self.policy),encoding='utf-8')
        tool=Path(__file__).resolve().parents[2]/'src/management/tools/capture_export.py'
        args=[sys.executable,str(tool),'--inventory',str(self.inv),'--selection',str(policy)]
        plan=self.root/'plan.json'
        result=subprocess.run(args+['--plan','--output',str(plan)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(plan.read_text(encoding='utf-8'))['results'][0]['decision'],'include')
        out=self.root/'cli-export'
        self.assertEqual(subprocess.run(args+['--output',str(out)],capture_output=True).returncode,0)
        self.assertNotEqual(subprocess.run(args+['--output',str(out)],capture_output=True).returncode,0)
