import copy
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from ntbox.environment_sample import sample,compare
from ntbox.registry_snapshot import capture,SnapshotRegistry

HASH=hashlib.sha256(b'same inventory').hexdigest()


class EnvironmentSampleTests(unittest.TestCase):
    def inventory(self):
        return dict(purpose='capture-resource-review',trace_incomplete=False,resources=[
            dict(kind='registry',key='HKEY_LOCAL_MACHINE\\Software\\Fixture',value='',view=32,
                 identity_complete=True,observed_successfully=True)])

    def take(self,kind=1,raw=b'abc',missing=False):
        class Registry:
            def read(self,key,view,name):
                if missing:raise OSError(2,'missing')
                return kind,raw
        return sample(self.inventory(),HASH,'test-host',Registry())

    def test_same_bytes_different_type_and_missing(self):
        working=self.take()
        self.assertEqual(compare(self.take(),working)['summary'],{'host-candidate':1})
        for baseline in (self.take(kind=3),self.take(raw=b'changed'),self.take(missing=True)):
            self.assertEqual(compare(baseline,working)['summary'],{'virtualize-candidate':1})
        self.assertEqual(compare(self.take(),self.take(missing=True))['summary'],{'review':1})

    def test_views_trace_identity_and_incomplete_evidence(self):
        working=self.take();other=copy.deepcopy(working)
        other['resources'][0]['identity']['view']=64
        with self.assertRaisesRegex(ValueError,'identities'):compare(other,working)
        other=copy.deepcopy(working);other['inventory_sha256']=hashlib.sha256(b'different').hexdigest()
        with self.assertRaisesRegex(ValueError,'same trace'):compare(other,working)
        other=copy.deepcopy(working);other['trace_incomplete']=True
        self.assertEqual(compare(other,working)['summary'],{'review':1})

    def test_merged_hkcr_and_metadata_are_not_classified_by_existence(self):
        for changes in (dict(key='HKEY_CLASSES_ROOT\\CLSID\\{fixture}'),dict(value=None),dict(observed_successfully=False),dict(view=0)):
            inventory=self.inventory();inventory['resources'][0].update(changes)
            class NoReads:
                def read(self,*args):raise AssertionError('Unexpected host read')
            report=sample(inventory,HASH,'host',NoReads())
            self.assertEqual(report['resources'][0]['status'],'review')

    @unittest.skipUnless(os.name=='nt','Windows absolute file identities')
    def test_file_bytes_missing_and_directory_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'dependency.dll';path.write_bytes(b'original')
            inventory=self.inventory()
            inventory['resources']=[dict(kind='file',path=str(path),pattern=False,
                identity_complete=True,observed_successfully=True)]
            baseline=sample(inventory,HASH,'baseline')
            path.write_bytes(b'changed')
            working=sample(inventory,HASH,'working')
            self.assertEqual(compare(baseline,working)['summary'],{'virtualize-candidate':1})
            path.unlink()
            missing=sample(inventory,HASH,'missing')
            self.assertEqual(compare(missing,working)['summary'],{'virtualize-candidate':1})
            path.mkdir()
            self.assertEqual(sample(inventory,HASH,'directory')['resources'][0]['status'],'review')

    def test_access_denied_is_not_absence(self):
        class Denied:
            def read(self,*args):raise OSError(5,'denied')
        denied=sample(self.inventory(),HASH,'denied',Denied())
        self.assertEqual(denied['resources'][0]['status'],'error')
        self.assertEqual(compare(denied,self.take())['summary'],{'review':1})

    def test_malformed_sample_cannot_become_a_host_or_virtualization_candidate(self):
        working=self.take()
        for changes in (dict(bytes=True),dict(bytes=-1),dict(sha256='bad'),dict(data_hex='ff'),
                        dict(type=True),dict(status='missing',code=5),dict(status='unknown'),dict(resource=True)):
            with self.subTest(changes=changes):
                report=copy.deepcopy(working);report['resources'][0].update(changes)
                with self.assertRaises(ValueError):compare(report,working)
        for changes in (dict(trace_incomplete='false'),dict(version=True),dict(inventory_sha256='bad'),dict(label='')):
            with self.subTest(changes=changes):
                report=copy.deepcopy(working);report.update(changes)
                with self.assertRaises(ValueError):compare(report,working)

    def test_sample_rejects_invalid_inventory_flags_before_reading(self):
        for flag in ('identity_complete','observed_successfully'):
            inventory=self.inventory();inventory['resources'][0][flag]='false'
            with self.assertRaisesRegex(ValueError,'observation flags'):sample(inventory,HASH,'fixture')

    def test_saved_scope_absence_is_distinct_from_unsampled_scope(self):
        scopes=[dict(hive='HKEY_LOCAL_MACHINE',subkey='Software\\Fixture',view=32)]
        saved=capture(scopes,'saved scope',lambda *a:([],[]));reader=SnapshotRegistry(saved)
        missing=sample(self.inventory(),HASH,'saved',reader,files=False)
        self.assertEqual(missing['resources'][0]['status'],'missing')
        for changes in (dict(view=64),dict(key='HKEY_LOCAL_MACHINE\\Software\\Outside')):
            inventory=self.inventory();inventory['resources'][0].update(changes)
            unknown=sample(inventory,HASH,'saved',reader,files=False)
            self.assertEqual(unknown['resources'][0]['status'],'review')
        saved['complete']=False
        with self.assertRaisesRegex(ValueError,'Complete'):SnapshotRegistry(saved)
        saved['complete']=True;del saved['issues']
        with self.assertRaisesRegex(ValueError,'Complete'):SnapshotRegistry(saved)

    def test_saved_registry_projection_never_reads_live_files(self):
        inventory=self.inventory();inventory['resources']=[dict(kind='file',path='C:\\not-read.bin',pattern=False,identity_complete=True,observed_successfully=True)]
        report=sample(inventory,HASH,'saved',registry=object(),files=False)
        self.assertEqual(report['resources'][0]['reason'],'file-bytes-not-in-registry-snapshot')
