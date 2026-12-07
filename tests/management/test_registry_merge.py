import copy,unittest
from ntbox.registry_merge import merge
from ntbox.registry import parse_reg,decode_reg
from ntbox.capture_export import write_reg


class RegistryMergeTests(unittest.TestCase):
    def test_overlay_raw_values_empty_keys_and_distinct_hives(self):
        base=dict(format='ntbox-registry-snapshot',version=1,keys=[
            dict(path='HKEY_CLASSES_ROOT\\CLSID\\{fixture}',values=[dict(name='',type=99,data_hex='aabb')])])
        captured=copy.deepcopy(base);captured['view']=32
        captured['keys'][0]['values'][0]['data_hex']='ccdd'
        captured['keys'].append(dict(path='HKEY_LOCAL_MACHINE\\Software\\Classes\\CLSID\\{fixture}',values=[]))
        output,report=merge(base,captured,32)
        self.assertEqual(len(output['keys']),2);self.assertEqual(len(report['overrides']),1)
        self.assertEqual(report['overrides'][0]['before']['data_hex'],'aabb')
        self.assertEqual(parse_reg(decode_reg(write_reg(output)))['keys'],output['keys'])
        self.assertEqual(base['keys'][0]['values'][0]['data_hex'],'aabb')
        self.assertFalse(report['HKCR_merge_performed'])

    def test_wrong_view_is_rejected_and_absent_resources_are_retained(self):
        base=dict(format='ntbox-registry-snapshot',version=1,keys=[dict(path='HKEY_CURRENT_USER\\Software\\Keep',values=[])])
        captured=dict(format='ntbox-registry-snapshot',version=1,view=32,keys=[])
        self.assertEqual(merge(base,captured,32)[0]['keys'],base['keys'])
        with self.assertRaisesRegex(ValueError,'view'):merge(base,captured,64)

    def test_explicit_source_precedence_retires_only_legacy_class_aliases(self):
        guid='{74233DB3-F72F-44EA-94DC-258A624037E6}'
        base=dict(format='ntbox-registry-snapshot',version=1,keys=[
            dict(path='HKEY_CLASSES_ROOT\\CLSID\\'+guid,values=[]),
            dict(path='HKEY_CLASSES_ROOT\\Wow6432Node\\CLSID\\'+guid+'\\InprocServer32',values=[]),
            dict(path='HKEY_CLASSES_ROOT\\TypeLib\\Keep',values=[])])
        captured=dict(format='ntbox-registry-snapshot',version=1,view=32,keys=[dict(
            path='HKEY_LOCAL_MACHINE\\Software\\Classes\\CLSID\\'+guid+'\\InprocServer32',
            values=[dict(name='',type=1,data_hex='78000000')])])
        output,report=merge(base,captured,32,prefer_captured_classes=True)
        self.assertEqual(len(output['keys']),2)
        self.assertEqual(len(report['retired_legacy_COM_aliases']),2)
        self.assertTrue(any(k['path'].startswith('HKEY_LOCAL_MACHINE') for k in output['keys']))
        self.assertFalse(report['HKCR_merge_performed'])
        self.assertEqual(len(merge(base,captured,32)[0]['keys']),4)
