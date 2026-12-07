import copy
import os
import unittest
from unittest.mock import patch
from ntbox.registry_snapshot import capture,difference,index,extract_view,project_subtrees


class RegistrySnapshotTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Windows registry reader')
    def test_unreadable_key_name_is_reported_instead_of_aborting_snapshot(self):
        from ntbox.registry_snapshot import read_tree
        with patch('winreg.OpenKey',side_effect=ValueError('embedded null character')):
            report=capture([dict(hive='HKEY_CURRENT_USER',subkey='Software',view=64)],'partial',read_tree)
        self.assertFalse(report['complete'])
        self.assertEqual(report['roots'][0]['keys'],[])
        self.assertIn('embedded null',report['issues'][0]['error'])

    def scopes(self):
        return [dict(hive='HKEY_LOCAL_MACHINE',subkey='Software\\Fixture',view=v) for v in (32,64)]

    def reader(self,hive,subkey,view):
        return [dict(path=hive+'\\'+subkey,values=[dict(name='',type=99,data_hex='00ff')])],[]

    def test_raw_types_views_empty_keys_and_changed_content(self):
        before=capture(self.scopes(),'before',self.reader);after=copy.deepcopy(before)
        key=after['roots'][0]['keys'][0]
        key['values'][0]['type']=3
        after['roots'][0]['keys'].append(dict(path=key['path']+'\\Empty',values=[]))
        result=difference(before,after)
        self.assertEqual(len(result['values']),1)
        self.assertEqual(result['values'][0]['before']['type'],99)
        self.assertEqual(result['added_keys'][0]['view'],32)
        self.assertEqual(index(before)[1][(64,key['path'].casefold(),'')]['data_hex'],'00ff')

    def test_errors_and_scope_boundaries_remain_visible(self):
        report=capture(self.scopes(),'partial',lambda *a:([],[dict(path='denied',code=5)]))
        self.assertFalse(report['complete']);self.assertEqual(len(report['issues']),2)
        with self.assertRaisesRegex(ValueError,'Duplicate'):capture(self.scopes()*2,'bad',self.reader)
        before=capture(self.scopes(),'before',self.reader)
        after=copy.deepcopy(before);after['roots'][0]['keys'][0]['path']='HKEY_CURRENT_USER\\Outside'
        with self.assertRaisesRegex(ValueError,'outside'):difference(before,after)
        after=copy.deepcopy(before);after['roots'][0]['scope']['view']=64
        with self.assertRaisesRegex(ValueError,'scopes'):difference(before,after)

    def test_extract_changed_key_keeps_unchanged_values_and_physical_hive(self):
        before=capture(self.scopes(),'before',self.reader);after=copy.deepcopy(before)
        key=after['roots'][0]['keys'][0]
        key['values'].append(dict(name='new',type=1,data_hex='0000'))
        result=extract_view(after,32,before)
        self.assertEqual(len(result['keys']),1);self.assertEqual(len(result['keys'][0]['values']),2)
        self.assertTrue(result['keys'][0]['path'].startswith('HKEY_LOCAL_MACHINE\\'))
        self.assertEqual(extract_view(after,64,before)['keys'],[])
        self.assertEqual(len(extract_view(after,64)['keys']),1)

    def test_removed_and_incomplete_resources_are_not_imported(self):
        before=capture(self.scopes(),'before',self.reader);after=copy.deepcopy(before)
        after['roots'][0]['keys'][0]['values']=[]
        self.assertEqual(extract_view(after,32,before)['keys'],[])
        after['complete']=False
        with self.assertRaisesRegex(ValueError,'Incomplete'):extract_view(after,32,before)
        with self.assertRaisesRegex(ValueError,'view'):extract_view(before,0)

    def test_projection_preserves_raw_data_views_case_and_absent_roots(self):
        before=capture(self.scopes(),'before',self.reader)
        key=before['roots'][0]['keys'][0]
        before['roots'][0]['keys'].append(dict(path=key['path']+'\\Child',values=[dict(name='Raw',type=99,data_hex='ff')]))
        scopes=[dict(hive='HKEY_LOCAL_MACHINE',subkey='software\\fixture\\child',view=32),
                dict(hive='HKEY_LOCAL_MACHINE',subkey='Software\\Missing',view=64)]
        projected=project_subtrees(before,scopes)
        self.assertEqual(projected['roots'][0]['keys'][0]['values'][0]['data_hex'],'ff')
        self.assertTrue(projected['roots'][0]['keys'][0]['path'].endswith('Child'))
        self.assertEqual(projected['roots'][1]['keys'],[])
        with self.assertRaisesRegex(ValueError,'Duplicate'):project_subtrees(before,scopes*2)
        with self.assertRaisesRegex(ValueError,'Overlapping'):project_subtrees(before,[self.scopes()[0],scopes[0]])

    def test_full_physical_hive_root_and_user_hive_projection(self):
        from ntbox.registry_snapshot import SnapshotRegistry,physical_path
        scopes=[dict(hive='HKEY_USERS',subkey='',view=64)]
        def reader(hive,subkey,view):
            return [dict(path=hive,values=[]),dict(path=hive+r'\Fixture',values=[dict(name='Raw',type=99,data_hex='00ff')])],[]
        report=capture(scopes,'full-hive',reader)
        self.assertEqual(physical_path('HKEY_USERS',''),'HKEY_USERS')
        self.assertEqual(SnapshotRegistry(report).read(r'HKEY_USERS\Fixture',64,'Raw'),(99,b'\0\xff'))
        self.assertEqual(project_subtrees(report,scopes)['roots'],report['roots'])
        with self.assertRaisesRegex(ValueError,'Overlapping'):
            project_subtrees(report,scopes+[dict(hive='HKEY_USERS',subkey='Fixture',view=64)])

    @unittest.skipUnless(os.name=='nt','Windows registry reader')
    def test_native_reader_root_join_and_reused_buffers_keep_exact_bytes(self):
        import ctypes
        from contextlib import nullcontext
        from types import SimpleNamespace
        from ntbox.registry_snapshot import read_tree
        opened=[];payloads=[bytes(range(256))*80,b'\xff\0\x01']
        def enum_value(handle,index,name,chars,reserved,kind,data,size):
            payload=payloads[index]
            if size._obj.value<len(payload):
                size._obj.value=len(payload);return 234
            name.value='LongerValueName' if index==0 else 'B'
            chars._obj.value=len(name.value);kind._obj.value=99
            ctypes.memmove(data,payload,len(payload));size._obj.value=len(payload);return 0
        def open_key(hive,path,*args):
            opened.append(path)
            if path not in ('','Child'):raise AssertionError(path)
            return nullcontext(1 if path=='' else 2)
        api=SimpleNamespace(RegEnumValueW=enum_value)
        with patch('ctypes.WinDLL',return_value=api),patch('winreg.OpenKey',side_effect=open_key),patch('winreg.QueryInfoKey',side_effect=lambda h:(1 if h==1 else 0,2,0)),patch('winreg.EnumKey',return_value='Child'):
            keys,issues=read_tree('HKEY_CURRENT_USER','',64)
        self.assertFalse(issues);self.assertEqual(opened,['','Child'])
        self.assertEqual({k['path'] for k in keys},{'HKEY_CURRENT_USER',r'HKEY_CURRENT_USER\Child'})
        for key in keys:
            values={v['name']:v for v in key['values']}
            self.assertEqual(bytes.fromhex(values['LongerValueName']['data_hex']),payloads[0])
            self.assertEqual(bytes.fromhex(values['B']['data_hex']),payloads[1])

    def test_full_hive_reports_access_errors_without_claiming_complete(self):
        scopes=[dict(hive='HKEY_LOCAL_MACHINE',subkey='',view=64)]
        report=capture(scopes,'partial',lambda *args:([dict(path='HKEY_LOCAL_MACHINE',values=[])],[dict(path=r'HKEY_LOCAL_MACHINE\SAM',code=5,error='denied')]))
        self.assertFalse(report['complete']);self.assertEqual(report['issues'][0]['view'],64)
