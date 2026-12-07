import json
from pathlib import Path
import unittest

from ntbox.com_profile import create
from ntbox.capture_export import digest, write_reg
from ntbox.native_profile import parse_snapshot
from ntbox.registry_snapshot import capture
from tools.studio_backend import read_draft
import test_com_closure as fixtures
from test_com_closure import C, PREFIXES, sz


class ComProfileTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ComClosureTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root
        self.inventory=self.root/'inventory.json';self.inventory.write_text(json.dumps(self.f.inventory),encoding='utf-8')
        self.working=self.root/'working.json';self.baseline=self.root/'baseline.json'
        self.empty=self.f.snapshot()
        for record in self.empty['roots']:record['keys']=[]
        self.baseline.write_text(json.dumps(self.empty),encoding='utf-8')

    def run_draft(self, name='Draft', **kwargs):
        self.working.write_text(json.dumps(self.f.snapshot()),encoding='utf-8')
        output=self.root/name
        result=create(self.f.config,self.inventory,self.baseline,self.working,output,**kwargs)
        report=json.loads((output/'profile-com.json').read_bytes())
        _,data,metadata,bundle=read_draft(output/'ntbox.toml')
        return result,report,data,metadata,bundle

    def test_absent_baseline_adds_physical_subtree_alias_and_preparable_bytes(self):
        self.f.key('CLSID\\'+C+'\\Opaque',dict(name='opaque',type=99,data_hex='00ff007f'))
        result,report,data,metadata,bundle=self.run_draft()
        self.assertEqual(report['summary'],{'include':1})
        self.assertIn(PREFIXES[1]+'CLSID\\'+C,data['registry']['owned_keys'])
        self.assertIn('HKEY_CLASSES_ROOT\\CLSID\\'+C,data['registry']['owned_keys'])
        records=parse_snapshot(bundle['paths']['snapshot'].read_bytes())['keys']
        self.assertEqual(len(records),3)
        self.assertEqual(next(k['values'][0] for k in records if k['path'].endswith('Opaque'))['type'],99)
        self.assertEqual(metadata['prepared_resources']['expected_files'][0]['sha256'],digest(self.root/'App/server.dll'))
        self.assertFalse(report['all_policy_automatic']);self.assertFalse(report['active_profile_changed'])
        self.assertFalse((self.root/'Draft/INCOMPLETE').exists())
        with self.assertRaisesRegex(ValueError,'overwrite'):
            create(self.f.config,self.inventory,self.baseline,self.working,self.root/'Draft')

    def test_equal_baseline_excludes_without_removing_existing_template(self):
        self.baseline.write_text(json.dumps(self.f.snapshot()),encoding='utf-8')
        self.f.bundle['paths']['snapshot'].write_bytes(write_reg(dict(keys=self.f.keys)))
        _,report,data,_,bundle=self.run_draft()
        self.assertEqual(report['summary'],{'exclude':1});self.assertEqual(report['routing_added'],[])
        self.assertEqual(len(parse_snapshot(bundle['paths']['snapshot'].read_bytes())['keys']),2)

    def test_uncovered_view_or_opposite_hive_is_review(self):
        for role in ('uncovered','other-hive','dual-hive'):
            snapshot=self.f.snapshot()
            if role=='uncovered':snapshot['roots']=snapshot['roots'][1:]
            elif role=='other-hive':
                snapshot['roots'][0]['keys']=[dict(path=k['path'].replace(PREFIXES[1],PREFIXES[0]),values=k['values']) for k in self.f.keys]
                snapshot['roots'][1]['keys']=[]
            else:snapshot['roots'][0]['keys']=[dict(path=PREFIXES[0]+'CLSID\\'+C,values=[])]
            self.baseline.write_text(json.dumps(snapshot),encoding='utf-8')
            _,report,_,_,bundle=self.run_draft(role)
            self.assertEqual(report['summary'],{'review':1})
            self.assertEqual(parse_snapshot(bundle['paths']['snapshot'].read_bytes())['keys'],[])

    def test_changed_subtree_replaces_stale_values_and_children_in_draft_only(self):
        snapshot=self.f.snapshot();self.baseline.write_text(json.dumps(snapshot),encoding='utf-8')
        self.f.key('CLSID\\'+C+'\\Stale',sz('obsolete'))
        self.f.bundle['paths']['snapshot'].write_bytes(write_reg(dict(keys=self.f.keys)))
        original=self.f.bundle['paths']['snapshot'].read_bytes();self.f.keys.pop()
        self.f.keys[0]['values']=[sz('new name')]
        _,report,_,_,bundle=self.run_draft()
        self.assertEqual(report['summary'],{'include':1})
        self.assertEqual(len(parse_snapshot(bundle['paths']['snapshot'].read_bytes())['keys']),2)
        self.assertEqual(self.f.bundle['paths']['snapshot'].read_bytes(),original)

    def test_input_draft_can_be_extended_and_hash_guard_is_preserved(self):
        result,_,_,_,_=self.run_draft('First')
        # Add an unrelated prepared file to exercise chaining of ordinary file captures.
        first=self.root/'First';metadata=json.loads((first/'draft.json').read_bytes())
        payload=first/'resources/extra.bin';payload.write_bytes(b'captured bytes')
        metadata['prepared_resources']['files']=[dict(path='resources/extra.bin',target='App/extra.bin',sha256=digest(payload))]
        metadata['prepared_resources']['expected_files'].append(dict(target='App/extra.bin',sha256=digest(payload)))
        (first/'draft.json').write_text(json.dumps(metadata),encoding='utf-8')
        _,report,_,metadata,bundle=self.run_draft('Second',draft=first/'ntbox.toml')
        self.assertTrue(report['input_draft_preserved'])
        self.assertEqual(bundle['prepared_files'][0]['path'].read_bytes(),b'captured bytes')
        self.assertEqual(len(bundle['expected_files']),2)
        bundle['paths']['snapshot'].write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):read_draft(self.root/'Second/ntbox.toml')

    def test_incomplete_baseline_refused_before_output(self):
        bad=dict(self.empty,complete=False);self.baseline.write_text(json.dumps(bad),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Complete physical'):
            self.run_draft('Bad')
        self.assertFalse((self.root/'Bad').exists())
