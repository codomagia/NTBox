"""Integration tests against the real x64 DLL. Run after scripts/build_native.py."""
import concurrent.futures
import ctypes as C
import json
import os
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[3]
P, U, W = C.c_void_p, C.c_uint, C.c_wchar_p
PU = C.POINTER(U)
DLL = C.CDLL(str(Path(os.environ.get('NTBOX_NATIVE_DIR', ROOT / 'artifacts/runtime/native/x64')) / 'ntbox_registry.dll'))
SIGNATURES = {
    'info': (U, [P,P,P]),
    'new': (P, []), 'free': (None, [P]), 'seal': (None, [P]),
    'seed_key': (U, [P,W,U,C.POINTER(P)]), 'open': (U, [P,W,U,C.POINTER(P)]),
    'create': (U, [P,W,U,C.POINTER(P),PU]),
    'seed_value': (U, [P,P,W,U,P,U]), 'set': (U, [P,P,W,U,P,U]),
    'seed_binding': (U, [P,P,W,U,W,W,W]), 'set_root': (U, [P,W]),
    'query': (U, [P,P,W,PU,P,PU]), 'delete_value': (U, [P,P,W]),
    'delete_key': (U, [P,P]), 'enum_key': (U, [P,P,U,P,PU]),
    'enum_value': (U, [P,P,U,P,PU,PU]),
}
for name, (ret, args) in SIGNATURES.items():
    fn = getattr(DLL, 'nb_' + name)
    fn.restype, fn.argtypes = ret, args


class NativeRegistryTests(unittest.TestCase):
    def test_file_uri_binding_uses_utf8_percent_encoding_and_relocates(self):
        from urllib.parse import quote
        key=self.key(seed=True)
        self.assertEqual(DLL.nb_seed_binding(self.db,key,'CodeBase',1,'App/library.dll','file:///',''),0)
        for root in ('E:\\Папка %\\😀','F:\\New Folder'):
            self.assertEqual(DLL.nb_set_root(self.db,root),0)
            expected='file:///'+quote(root.replace('\\','/')+'/App/library.dll',safe='/:')
            self.assertEqual(self.get(key,'CodeBase'),(1,(expected+'\0').encode('utf-16-le')))

    def test_unambiguous_classes_alias_uses_physical_cow_and_preserves_views(self):
        for view in (32,64):
            path=r'HKEY_LOCAL_MACHINE\Software\Classes\TypeLib\AliasFixture'
            physical=self.key(path,view=view,seed=True)
            self.put(physical,'value',bytes([view]),seed=True)
            logical=P()
            self.assertEqual(DLL.nb_open(self.db,r'HKEY_CLASSES_ROOT\TypeLib\AliasFixture',view,C.byref(logical)),0)
            self.assertEqual(self.get(logical,'value'),(3,bytes([view])))
            self.put(logical,'write',b'cow')
            self.assertEqual(self.get(physical,'write'),(3,b'cow'))
            child=self.key(r'HKEY_CLASSES_ROOT\TypeLib\AliasFixture\NewChild',view=view)
            direct=P()
            self.assertEqual(DLL.nb_open(self.db,path+r'\NewChild',view,C.byref(direct)),0)
            self.assertEqual(child.value,direct.value)
            self.assertEqual(self.names(logical),['NewChild'])
        # Two real hives cannot be collapsed into a single borrowed handle.
        self.key(r'HKEY_CURRENT_USER\Software\Classes\TypeLib\AliasFixture',seed=True)
        rejected=P()
        self.assertEqual(DLL.nb_open(self.db,r'HKEY_CLASSES_ROOT\TypeLib\AliasFixture',32,C.byref(rejected)),50)
        self.assertFalse(rejected.value)

    def test_legacy_hkcr_and_deleted_logical_key_do_not_fall_through(self):
        physical=self.key(r'HKEY_LOCAL_MACHINE\Software\Classes\TypeLib\Legacy',seed=True)
        self.put(physical,'value',b'physical',seed=True)
        logical=self.key(r'HKEY_CLASSES_ROOT\TypeLib\Legacy',seed=True)
        self.put(logical,'value',b'legacy',seed=True)
        opened=P()
        self.assertEqual(DLL.nb_open(self.db,r'HKEY_CLASSES_ROOT\TypeLib\Legacy',32,C.byref(opened)),0)
        self.assertEqual(self.get(opened,'value'),(3,b'legacy'))
        self.assertEqual(DLL.nb_delete_key(self.db,logical),0)
        self.assertEqual(DLL.nb_open(self.db,r'HKEY_CLASSES_ROOT\TypeLib\Legacy',32,C.byref(opened)),2)

    def setUp(self):
        self.db = DLL.nb_new()
        self.assertTrue(self.db)
        self.addCleanup(DLL.nb_free, self.db)

    def key(self, path=r'HKEY_CURRENT_USER\Software\Test', view=32, seed=False):
        key = P()
        if seed:
            status = DLL.nb_seed_key(self.db, path, view, C.byref(key))
        else:
            status = DLL.nb_create(self.db, path, view, C.byref(key), None)
        self.assertEqual(status, 0, path)
        return key

    def put(self, key, name, data, kind=3, seed=False):
        raw = C.create_string_buffer(data)
        fn = DLL.nb_seed_value if seed else DLL.nb_set
        self.assertEqual(fn(self.db, key, name, kind, raw, len(data)), 0)

    def get(self, key, name):
        size, kind = U(), U()
        self.assertEqual(DLL.nb_query(self.db,key,name,C.byref(kind),None,C.byref(size)),0)
        data = C.create_string_buffer(size.value)
        self.assertEqual(DLL.nb_query(self.db,key,name,C.byref(kind),data,C.byref(size)),0)
        return kind.value, data.raw

    def names(self, key, values=False):
        names=[]
        for index in range(100):
            buf=C.create_unicode_buffer(1024); size=U(1024); kind=U()
            fn=DLL.nb_enum_value if values else DLL.nb_enum_key
            args=[self.db,key,index,buf,C.byref(size)] + ([C.byref(kind)] if values else [])
            status=fn(*args)
            if status==259:
                return names
            self.assertEqual(status,0)
            names.append(buf.value)
        self.fail('Enumeration did not terminate')

    def test_info_visible_snapshot_bindings_views_and_deleted_handles(self):
        key=self.key(seed=True)
        child=self.key(r'HKEY_CURRENT_USER\Software\Test\дочерний',seed=True)
        self.key(r'HKEY_CURRENT_USER\Software\Test\дочерний\grandchild',seed=True)
        self.key(r'HKEY_CURRENT_USER\Software\Test\elsewhere',view=64)
        self.put(key,'overridden',b'x'*100,seed=True)
        self.put(key,'removed',b'x'*200,seed=True)
        self.assertEqual(DLL.nb_seed_binding(self.db,key,'path',1,'App/tool.dll','"','", 7'),0)
        self.assertEqual(DLL.nb_set_root(self.db,r'C:\portable'),0)
        DLL.nb_seal(self.db)
        self.put(key,'overridden',b'123')
        self.put(key,'',b'')
        self.assertEqual(DLL.nb_delete_value(self.db,key,'removed'),0)
        info=(U*5)()
        self.assertEqual(DLL.nb_info(self.db,key,info),0)
        self.assertEqual(list(info),[1,len('дочерний'),3,len('overridden'),len(self.get(key,'path')[1])])
        self.assertEqual(DLL.nb_delete_key(self.db,self.key(r'HKEY_CURRENT_USER\Software\Test\дочерний\grandchild')),0)
        self.assertEqual(DLL.nb_delete_key(self.db,child),0)
        self.assertEqual(DLL.nb_info(self.db,key,info),0)
        self.assertEqual(list(info)[:2],[0,0])
        info[:]=[77]*5
        self.assertEqual(DLL.nb_info(self.db,child,info),1018)
        self.assertEqual(list(info),[77]*5)
        self.assertEqual(DLL.nb_info(self.db,key,None),87)

    def test_base_override_tombstone_and_rewrite(self):
        k=self.key(seed=True)
        self.put(k,'State',b'base',seed=True)
        DLL.nb_seal(self.db)
        self.put(k,'STATE',b'new')
        self.assertEqual(self.get(k,'state'),(3,b'new'))
        self.assertEqual(len(self.names(k,True)),1)
        self.assertEqual(DLL.nb_delete_value(self.db,k,'state'),0)
        self.assertEqual(self.names(k,True),[])
        self.assertEqual(DLL.nb_delete_value(self.db,k,'state'),2)
        self.put(k,'State',b'after-delete')
        self.assertEqual(self.get(k,'state')[1],b'after-delete')

    def test_key_recreation_does_not_revive_old_handle(self):
        old=self.key(seed=True); self.put(old,'x',b'base',seed=True)
        DLL.nb_seal(self.db)
        self.assertEqual(DLL.nb_delete_key(self.db,old),0)
        fresh=self.key()
        self.assertNotEqual(old.value,fresh.value)
        size=U()
        self.assertEqual(DLL.nb_query(self.db,old,'x',None,None,C.byref(size)),1018)
        self.assertEqual(DLL.nb_query(self.db,fresh,'x',None,None,C.byref(size)),2)

    def test_hierarchy_and_nonempty_delete(self):
        parent=self.key(r'HKEY_CURRENT_USER\P')
        child=self.key(r'HKEY_CURRENT_USER\P\Child')
        grand=self.key(r'HKEY_CURRENT_USER\P\Child\Grand')
        self.assertEqual(self.names(parent),['Child'])
        self.assertEqual(DLL.nb_delete_key(self.db,child),1020)
        self.assertEqual(DLL.nb_delete_key(self.db,grand),0)
        self.assertEqual(DLL.nb_delete_key(self.db,child),0)
        self.assertEqual(self.names(parent),[])

    def test_hives_views_unicode_and_case(self):
        keys=[self.key(r'HKEY_CURRENT_USER\Тест',32),self.key(r'HKEY_CURRENT_USER\Тест',64),
              self.key(r'HKEY_LOCAL_MACHINE\Тест',32)]
        for i,k in enumerate(keys): self.put(k,'ПАРАМЕТР',bytes([i]))
        found=P()
        self.assertEqual(DLL.nb_open(self.db,r'hkey_current_user\тест',32,C.byref(found)),0)
        self.assertEqual(found.value,keys[0].value)
        for i,k in enumerate(keys): self.assertEqual(self.get(k,'параметр')[1],bytes([i]))

    def test_sizes_default_value_and_raw_types(self):
        k=self.key(); self.put(k,None,b'\x00\xff\x12',kind=0x123)
        raw=C.create_string_buffer(b'ZZZZ'); size=U(2); kind=U()
        self.assertEqual(DLL.nb_query(self.db,k,'',C.byref(kind),raw,C.byref(size)),234)
        self.assertEqual(raw.raw,b'ZZZZ\0'); self.assertEqual(size.value,3)
        self.assertEqual(kind.value,0x123)
        self.put(k,'empty',b'')
        self.assertEqual(self.get(k,'empty'),(3,b''))
        self.assertEqual(self.get(k,None),(0x123,b'\x00\xff\x12'))

    def test_name_buffer_contract(self):
        k=self.key(); self.put(k,'LongName',b'x')
        buf=C.create_unicode_buffer('X',2); size=U(2)
        self.assertEqual(DLL.nb_enum_value(self.db,k,0,buf,C.byref(size),None),234)
        self.assertEqual(size.value,9); self.assertEqual(buf.value,'X')

    def test_merged_enumeration_and_caller_buffer_ownership(self):
        k=self.key(seed=True)
        self.put(k,'Keep',b'base',seed=True)
        self.put(k,'Override',b'old',seed=True)
        self.put(k,'Remove',b'old',seed=True)
        DLL.nb_seal(self.db)
        self.put(k,'override',b'new')
        self.assertEqual(DLL.nb_delete_value(self.db,k,'remove'),0)
        raw=C.create_string_buffer(b'owned')
        self.assertEqual(DLL.nb_set(self.db,k,'Added',3,raw,5),0)
        raw.value=b'other'
        self.assertEqual(self.get(k,'Added')[1],b'owned')
        self.assertEqual({n.lower() for n in self.names(k,True)},{'keep','override','added'})

    def test_independent_databases(self):
        first=self.key(); self.put(first,'x',b'local')
        other=DLL.nb_new()
        self.assertTrue(other)
        try:
            found=P()
            self.assertEqual(DLL.nb_open(other,r'HKEY_CURRENT_USER\Software\Test',32,C.byref(found)),2)
            self.assertEqual(DLL.nb_set(other,first,'x',3,None,0),87)
        finally:
            DLL.nb_free(other)

    def test_relocatable_binding_and_literal_cow_override(self):
        k=self.key(seed=True)
        self.assertEqual(DLL.nb_seed_binding(self.db,k,'path',1,'App/lib.dll','"','", 103'),0)
        self.assertEqual(DLL.nb_set_root(self.db,r'E:\First'),0)
        DLL.nb_seal(self.db)
        self.assertEqual(self.get(k,'path'),(1,'"E:\\First\\App\\lib.dll", 103\0'.encode('utf-16-le')))
        self.assertEqual(DLL.nb_set_root(self.db,r'F:\Перенос'),0)
        self.assertEqual(self.get(k,'path')[1].decode('utf-16-le'),'"F:\\Перенос\\App\\lib.dll", 103\0')
        self.put(k,'path','manual\0'.encode('utf-16-le'),kind=1)
        self.assertEqual(DLL.nb_set_root(self.db,r'G:\Again'),0)
        self.assertEqual(self.get(k,'path')[1].decode('utf-16-le'),'manual\0')
        self.assertEqual(DLL.nb_seed_binding(self.db,k,'other',1,'App','',''),5)

    def test_binding_validation_and_expand_type(self):
        k=self.key(seed=True)
        for relative in ('../outside','C:/host','/host','App/../../host'):
            self.assertEqual(DLL.nb_seed_binding(self.db,k,'path',1,relative,'',''),87)
        self.assertEqual(DLL.nb_seed_binding(self.db,k,'path',4,'App','',''),87)
        self.assertEqual(DLL.nb_set_root(self.db,'relative'),87)
        self.assertEqual(DLL.nb_seed_binding(self.db,k,'path',2,'App','',''),0)
        self.assertEqual(DLL.nb_set_root(self.db,'F:\\'),0)
        self.assertEqual(self.get(k,'path'),(2,'F:\\App\0'.encode('utf-16-le')))

    def test_forward_slash_is_literal_key_character(self):
        parent=self.key(r'HKEY_LOCAL_MACHINE\MMSClient')
        self.key(r'HKEY_LOCAL_MACHINE\MMSClient\MMS TCP/IP')
        self.assertEqual(self.names(parent),['MMS TCP/IP'])

    def test_sealed_base_and_invalid_path(self):
        k=self.key(seed=True); DLL.nb_seal(self.db)
        self.assertEqual(DLL.nb_seed_value(self.db,k,'x',3,None,0),5)
        found=P()
        self.assertEqual(DLL.nb_seed_key(self.db,'ROOT',32,C.byref(found)),5)
        self.assertEqual(DLL.nb_create(self.db,'ROOT\\',32,C.byref(found),None),87)
        self.assertEqual(DLL.nb_create(self.db,'ROOT',0,C.byref(found),None),87)

    def test_concurrent_writers_no_torn_values(self):
        k=self.key(); DLL.nb_seal(self.db)
        def worker(i):
            name=f'Thread{i}'
            for n in range(150):
                data=struct.pack('<II',i,n)*16
                self.put(k,name,data)
                self.assertEqual(self.get(k,name)[1],data)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker,range(8)))
        self.assertEqual(len(self.names(k,True)),8)

    def test_real_profile_seed_and_readback(self):
        fixture=os.environ.get('NTBOX_REGISTRY_FIXTURE')
        if not fixture:self.skipTest('Optional application fixture: set NTBOX_REGISTRY_FIXTURE to external registry.json')
        snapshot=json.loads(Path(fixture).read_text(encoding='utf-8'))
        count=0
        for key in snapshot['keys']:
            k=self.key(key['path'],seed=True)
            for value in key['values']:
                data=bytes.fromhex(value['data_hex'])
                self.put(k,value['name'],data,kind=value['type'],seed=True)
                self.assertEqual(self.get(k,value['name']),(value['type'],data))
                count+=1
        self.assertEqual(count,155192)
        DLL.nb_seal(self.db)


if __name__=='__main__':
    unittest.main(verbosity=2)
