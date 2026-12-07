import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.capture_inventory import analyze
from ntbox.capture_export import export,preview
from ntbox.environment_sample import sample
from ntbox.native_profile import parse_snapshot
from ntbox.registry_snapshot import capture
from ntbox.resource_pipeline import selection_from_diff,profile_from_export
from tools.studio_backend import read_draft


class ResourcePipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.key='HKEY_CURRENT_USER\\Software\\PipelineFixture'
        self.logs=self.root/'registry-1.jsonl'
        self.logs.write_text(''.join(json.dumps(dict(version=1,event='registry',mode='capture',
            api='RegQueryValueExW',pid=1,key=self.key,value=name,view=32,route='host',
            result=dict(domain='win32',success=True,code=0)))+'\n' for name in ('changed','same')),encoding='utf-8')
        self.inventory=self.root/'inventory.json';self.report=analyze([self.logs])
        self.inventory.write_text(json.dumps(self.report),encoding='utf-8')
        fingerprint=hashlib.sha256(self.inventory.read_bytes()).hexdigest()
        class Registry:
            def __init__(self,changed=False):self.changed=changed
            def read(self,key,view,name):return 99,b'\xff\x00' if name=='changed' and self.changed else b'old'
        self.Registry=Registry
        self.baseline=self.root/'baseline.json';self.working=self.root/'working.json'
        self.baseline.write_text(json.dumps(sample(self.report,fingerprint,'fixture baseline',Registry())),encoding='utf-8')
        self.working.write_text(json.dumps(sample(self.report,fingerprint,'fixture working',Registry(True))),encoding='utf-8')
        self.selection=self.root/'Selection'
        selection_from_diff(self.inventory,self.baseline,self.working,self.selection)
        self.archive=self.root/'Archive'
        with patch('ntbox.capture_export.HostRegistry',return_value=Registry(True)):
            export(self.inventory,self.selection/'selection.json',self.archive)
        source=self.root/'Template';(source/'App').mkdir(parents=True);(source/'App/main.exe').write_bytes(b'fixture exe')
        self.config=initialize(source,'App/main.exe','pipeline fixture')
        self.config.write_text(self.config.read_text(encoding='utf-8').replace('payload = "."','payload = "App"'),encoding='utf-8')

    def test_exact_values_in_one_key_have_independent_decisions(self):
        plan=preview(self.inventory,self.selection/'selection.json')['results']
        self.assertEqual([p['decision'] for p in plan],['include','exclude'])
        captured=json.loads((self.archive/'registry-32.json').read_bytes())
        self.assertEqual([v['name'] for v in captured['keys'][0]['values']],['changed'])
        self.assertEqual(captured['keys'][0]['values'][0]['data_hex'],'ff00')
        self.assertEqual(captured['keys'][0]['values'][0]['type'],99)

    def test_export_rejects_bytes_changed_after_comparison(self):
        with patch('ntbox.capture_export.HostRegistry',return_value=self.Registry(False)):
            result=export(self.inventory,self.selection/'selection.json',self.root/'Drifted')
        self.assertEqual(result['status'],'partial')
        self.assertIn('working sample',next(r['error'] for r in result['results'] if r['status']=='failed'))

    def test_new_ownership_requires_complete_subtree_and_preserves_supporting_values(self):
        output=self.root/'Draft'
        with self.assertRaisesRegex(ValueError,'registry-working'):
            profile_from_export(self.config,self.archive,output)
        self.assertFalse(output.exists())
        physical=capture([dict(hive='HKEY_CURRENT_USER',subkey='Software\\PipelineFixture',view=32)],'synthetic physical working',lambda *a:([
            dict(path=self.key,values=[dict(name='changed',type=99,data_hex='ff00'),dict(name='same',type=99,data_hex=b'old'.hex()),
                dict(name='untraced-supporting-value',type=3,data_hex='abcd')]),
            dict(path=self.key+'\\Child',values=[])],[]))
        snapshot=self.root/'physical.json';snapshot.write_text(json.dumps(physical),encoding='utf-8')
        original=self.config.read_bytes()
        result=profile_from_export(self.config,self.archive,output,registry_working=snapshot)
        self.assertEqual(self.config.read_bytes(),original)
        source,data,metadata,bundle=read_draft(result['draft'])
        self.assertIn(self.key,data['registry']['owned_keys'])
        registry=parse_snapshot(bundle['paths']['snapshot'].read_bytes())
        key=next(k for k in registry['keys'] if k['path']==self.key)
        self.assertEqual(len(key['values']),3);self.assertIn(self.key+'\\Child',[k['path'] for k in registry['keys']])
        self.assertFalse(json.loads((output/'profile-resources.json').read_bytes())['all_policy_automatic'])
        bundle['paths']['snapshot'].write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):read_draft(result['draft'])

    def test_other_view_and_tampered_archive_are_not_silently_imported(self):
        with self.assertRaisesRegex(ValueError,'views differ'):
            profile_from_export(self.config,self.archive,self.root/'Wrong view',arch='x64')
        path=self.archive/'registry-32.json';path.write_bytes(path.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            profile_from_export(self.config,self.archive,self.root/'Tampered')

    def test_changed_logs_and_sample_identities_cannot_generate_policy(self):
        working=json.loads(self.working.read_bytes());working['resources'][0]['identity']['value']='other'
        self.working.write_text(json.dumps(working),encoding='utf-8')
        with self.assertRaises(ValueError):selection_from_diff(self.inventory,self.baseline,self.working,self.root/'Bad identity')
        self.logs.write_bytes(self.logs.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'changed'):selection_from_diff(self.inventory,self.baseline,self.working,self.root/'Stale logs')
