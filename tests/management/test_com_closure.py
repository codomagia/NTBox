import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize, load
from ntbox.capture_inventory import analyze
from ntbox.com_closure import expand, run, PREFIXES
from ntbox.registry_snapshot import capture


C = '{11111111-1111-1111-1111-111111111111}'
T = '{22222222-2222-2222-2222-222222222222}'
I = '{33333333-3333-3333-3333-333333333333}'
P = '{44444444-4444-4444-4444-444444444444}'


def sz(value, name=''):
    return dict(name=name, type=1, data_hex=(value+'\0').encode('utf-16-le').hex())


class ComClosureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name); (self.root/'App').mkdir()
        (self.root/'App/main.exe').write_bytes(b'fixture')
        self.config = initialize(self.root,'App/main.exe','closure fixture')
        raw = bytearray(88); raw[:2] = b'MZ'; struct.pack_into('<I',raw,60,64)
        raw[64:68] = b'PE\0\0'; struct.pack_into('<H',raw,68,0x14c); struct.pack_into('<H',raw,86,0x2000)
        (self.root/'App/server.dll').write_bytes(raw)
        self.bundle = load(self.config)
        self.bundle['paths']['path_rules'].write_text(json.dumps(dict(version=1,
            prefixes=[dict(source='C:\\Old',target='App')], system_components={})), encoding='utf-8')
        self.keys = []
        self.key('CLSID\\'+C)
        self.key('CLSID\\'+C+'\\InprocServer32',sz('C:\\Old\\server.dll'))
        self.event = dict(version=1,event='com',mode='capture',api='CoCreateInstance',pid=10,tid=11,
                          clsid=C,iid=C,flags=1,route='host',result=dict(domain='hresult',success=True,code=0))
        self.log = self.root/'com-1.jsonl'; self.log.write_text(json.dumps(self.event)+'\n',encoding='utf-8')
        self.inventory = analyze([self.log])

    def key(self, tail, *values, hive=1):
        self.keys.append(dict(path=PREFIXES[hive]+tail,values=list(values)))

    def snapshot(self, view=32):
        scopes = [dict(hive=p.split('\\')[0],subkey='Software\\Classes',view=view) for p in PREFIXES]
        return capture(scopes,'fixture',lambda hive,subkey,view:
                       ([k for k in self.keys if k['path'].startswith(hive+'\\')],[]))

    def test_native_typelib_interface_proxy_and_progid_closure_preserves_bytes(self):
        self.key('CLSID\\'+C+'\\TypeLib',sz(T)); self.key('CLSID\\'+C+'\\ProgID',sz('Example.App'))
        self.key('TypeLib\\'+T); self.key('TypeLib\\'+T+'\\1.0\\0\\win32',sz('C:\\Old\\server.dll'))
        self.key('Interface\\'+I); self.key('Interface\\'+I+'\\TypeLib',sz(T))
        self.key('Interface\\'+I+'\\ProxyStubClsid32',sz(P))
        self.key('CLSID\\'+P); self.key('CLSID\\'+P+'\\InprocServer32',sz('C:\\Old\\server.dll'))
        self.key('Example.App',dict(name='opaque',type=99,data_hex='00ff007f'))
        self.key('Example.App\\CLSID',sz(C))
        selected, report = expand(self.bundle,self.inventory,self.snapshot(),'x86')
        self.assertEqual(report['summary'],{'selected':5}); self.assertTrue(report['registration_closure_resolved'])
        self.assertEqual(len(report['files']),1)
        self.assertEqual(selected['keys'],sorted(self.keys,key=lambda k:k['path'].casefold()))
        self.assertFalse(report['host_registry_read']); self.assertFalse(report['HKCR_data_synthesized'])

    def test_dual_physical_hive_is_review_even_when_bytes_match(self):
        self.key('CLSID\\'+C,hive=0)
        selected, report = expand(self.bundle,self.inventory,self.snapshot(),'x86')
        self.assertEqual(selected['keys'],[]); self.assertIn('Multiple physical',report['nodes'][0]['reason'])

    def test_missing_hive_scope_is_not_absence(self):
        snapshot = self.snapshot(); snapshot['roots'] = snapshot['roots'][1:]
        selected, report = expand(self.bundle,self.inventory,snapshot,'x86')
        self.assertEqual(selected['keys'],[]); self.assertIn('outside saved',report['nodes'][0]['reason'])

    def test_other_view_and_wrong_pe_are_not_selected(self):
        selected, report = expand(self.bundle,self.inventory,self.snapshot(),'x64')
        self.assertEqual(selected['keys'],[])
        self.assertEqual(report['summary'],{'review':1})
        selected, report = expand(self.bundle,self.inventory,self.snapshot(64),'x64')
        self.assertEqual(selected['keys'],[]); self.assertIn('architecture',report['nodes'][0]['reason'])

    def test_system_server_and_treatas_cycle_require_review(self):
        self.keys[-1]['values'] = [sz('C:\\Windows\\System32\\server.dll')]
        selected, report = expand(self.bundle,self.inventory,self.snapshot(),'x86')
        self.assertEqual(selected['keys'],[]); self.assertIn('windows-component',report['nodes'][0]['reason'])
        self.key('CLSID\\'+C+'\\TreatAs',sz(C))
        selected, report = expand(self.bundle,self.inventory,self.snapshot(),'x86')
        self.assertEqual(len(report['nodes']),1); self.assertEqual(report['summary'],{'review':1})

    def test_managed_dependency_files_use_existing_identity_resolver(self):
        self.keys[-1]['values'] = [sz('mscoree.dll'),sz('Example','assembly')]
        (self.root/'App/dependency.dll').write_bytes(b'dependency')
        with patch('ntbox.com_closure.Resolver.resolve',return_value=('App/server.dll',dict(dependencies=['App/dependency.dll']))):
            selected,report = expand(self.bundle,self.inventory,self.snapshot(),'x86')
        self.assertEqual(report['summary'],{'selected':1}); self.assertEqual(len(report['files']),2)

    def test_operation_refuses_overwrite_and_source_log_drift(self):
        inventory = self.root/'inventory.json'; inventory.write_text(json.dumps(self.inventory),encoding='utf-8')
        snapshot = self.root/'snapshot.json'; snapshot.write_text(json.dumps(self.snapshot()),encoding='utf-8')
        output = self.root/'Closure'
        result = run(self.config,inventory,snapshot,output,'x86')
        self.assertEqual(result['files'],1); self.assertTrue((output/'registry.reg').is_file())
        self.assertFalse((output/'INCOMPLETE').exists())
        with self.assertRaisesRegex(ValueError,'overwrite'): run(self.config,inventory,snapshot,output,'x86')
        self.log.write_text('',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'changed'): run(self.config,inventory,snapshot,self.root/'Drift','x86')
        self.assertFalse((self.root/'Drift').exists())
