from copy import deepcopy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from ntbox.bundle import initialize, load
from ntbox.installation_resources import select, Bindings
from unittest.mock import patch


GUID='{B1B2586D-9D61-49CD-8E22-6EF8D055A409}'
TLB='{D43ABC28-9D8D-441D-A9A0-C239C79C0F33}'
IFACE='{E75C9A9E-19FA-4470-B4E5-AFC469AB6D32}'


def value(name,data,kind=1):
    return dict(name=name,type=kind,data_hex=((data+'\0').encode('utf-16-le') if isinstance(data,str) else data).hex())


class InstallationSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'App').mkdir();(self.root/'App/main.exe').write_bytes(b'app')
        self.bundle=load(initialize(self.root,'App/main.exe','fixture'))
        self.bundle['paths']['payload']=self.root/'App'
        self.bundle['config']['registry']['owned_keys']=['HKEY_CURRENT_USER\\Software\\FixtureApp']
        dos=bytearray(64);dos[:2]=b'MZ';struct.pack_into('<I',dos,60,64)
        pe=bytearray(24);pe[:4]=b'PE\0\0';struct.pack_into('<H',pe,4,0x14c);struct.pack_into('<H',pe,22,0x2000)
        (self.root/'App/server.dll').write_bytes(dos+pe+b'fixture')
        self.policy=dict(version=1,prefixes=[dict(source='C:\\Installed\\Fixture',target='App')],
            system_components={},state_values=[],clear_history_keys=[])
        self.bundle['paths']['path_rules'].write_text(json.dumps(self.policy),encoding='utf-8')
        self.keys=[]
        self.key('CLSID\\'+GUID+'\\InprocServer32',[value('','C:\\Installed\\Fixture\\server.dll'),value('ThreadingModel','Both')])
        self.key('CLSID\\'+GUID+'\\ProgID',[value('','Fixture.Document')])
        self.key('Fixture.Document\\CLSID',[value('',GUID)])
        self.key('Fixture.DocumentExtra\\CLSID',[value('',GUID)])
        self.key('TypeLib\\'+TLB+'\\1.0\\0\\win32',[value('','C:\\Installed\\Fixture\\server.dll')])
        self.key('Interface\\'+IFACE+'\\TypeLib',[value('',TLB)])
        self.key('CLSID\\{00000000-0000-0000-0000-000000000001}\\InprocServer32',[value('','C:\\Windows\\System32\\system.dll')])
        self.keys.append(dict(path='HKEY_CURRENT_USER\\Software\\FixtureApp',values=[value('binary',b'\x00\xff',77)]))
        self.snapshot=dict(format='ntbox-physical-registry-snapshot',version=1,label='installed',complete=True,
            roots=[dict(scope=dict(hive='HKEY_LOCAL_MACHINE',subkey='Software\\Classes',view=32),keys=self.keys[:-1]),
                   dict(scope=dict(hive='HKEY_CURRENT_USER',subkey='Software\\FixtureApp',view=32),keys=self.keys[-1:])])

    def key(self,tail,values):
        self.keys.append(dict(path='HKEY_LOCAL_MACHINE\\Software\\Classes\\'+tail,values=values))

    def test_unchanged_registration_and_links_kept_system_and_siblings_excluded(self):
        before=deepcopy(self.snapshot);before['label']='before'
        old=deepcopy(self.snapshot)
        selected,policy,report=select(self.snapshot,self.bundle,self.policy,before=before)
        paths=[k['path'] for k in selected['keys']]
        self.assertTrue(any(IFACE in p for p in paths))
        self.assertTrue(any('Fixture.Document\\CLSID' in p for p in paths))
        self.assertFalse(any('Fixture.DocumentExtra' in p or '000000000001' in p for p in paths))
        self.assertEqual(report['unchanged_keys'],len(selected['keys']))
        self.assertFalse(report['legacy_registry_used']);self.assertFalse(report['HKCR_data_synthesized'])
        self.assertTrue(all(not p.startswith('HKEY_CLASSES_ROOT') for p in paths))
        self.assertIn(self.snapshot['roots'][1]['keys'][0],selected['keys'])
        self.assertEqual(self.snapshot,old);self.assertEqual(policy,self.policy)

    def test_new_source_path_requires_file_bytes_not_a_matching_basename(self):
        source=self.root/'old install/server.dll';source.parent.mkdir();source.write_bytes(b'wrong bytes')
        self.keys[0]['values'][0]=value('',str(source))
        selected,_,report=select(self.snapshot,self.bundle,self.policy)
        self.assertFalse(any('CLSID\\'+GUID in k['path'] for k in selected['keys']))
        source.write_bytes((self.root/'App/server.dll').read_bytes())
        selected,policy,report=select(self.snapshot,self.bundle,self.policy)
        self.assertTrue(any('CLSID\\'+GUID in k['path'] for k in selected['keys']))
        self.assertEqual(len(report['file_identity_bindings']),1)
        self.assertIn(dict(source=str(source),target='App/server.dll'),policy['prefixes'])
        self.assertEqual(source.read_bytes(),(self.root/'App/server.dll').read_bytes())

    def test_incomplete_snapshot_rejected_and_other_view_not_substituted(self):
        self.snapshot['complete']=False
        with self.assertRaisesRegex(ValueError,'Incomplete'):select(self.snapshot,self.bundle,self.policy)
        self.snapshot['complete']=True
        selected,_,_=select(self.snapshot,self.bundle,self.policy,view=64)
        self.assertEqual(selected['keys'],[])

    def test_windows_component_is_not_claimed_by_a_duplicate_payload_file(self):
        bindings=Bindings(self.bundle,self.policy)
        with patch.object(bindings,'digest',side_effect=AssertionError('No Windows file inference')):
            result=bindings.bind('C:\\Windows\\System32\\server.dll')
        self.assertEqual(result['status'],'host')
        self.assertEqual(bindings.evidence,[])
