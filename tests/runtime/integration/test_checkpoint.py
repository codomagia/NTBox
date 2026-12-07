import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'src/management'))
from ntbox.checkpoint import api,capture,save,restore

LIB=Path(os.environ.get('NTBOX_NATIVE_DIR',ROOT/'artifacts/runtime/native-zig/x64'))/'ntbox_registry.dll'
HASH='a'*64


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.dll=api(LIB)
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'state.json'
        self.records=[{'path':'HKEY_CURRENT_USER\\Тест','view':32,'values':[
            {'name':'','type':3,'data_hex':'00ff12'}, {'name':'empty','type':1,'data_hex':''}]}]

    def test_new_process_restores_identical_visible_state(self):
        save(self.path,self.records,HASH)
        db=restore(self.dll,self.path,HASH)
        try: expected=capture(self.dll,db)
        finally: self.dll.nb_free(db)
        code='from ntbox.checkpoint import *; import sys; d=api(sys.argv[1]); b=restore(d,sys.argv[2],sys.argv[3]); print(json.dumps(capture(d,b))); d.nb_free(b)'
        out=subprocess.check_output([sys.executable,'-c',code,str(LIB),str(self.path),HASH],cwd=ROOT/'src/management',text=True)
        self.assertEqual(json.loads(out),expected)

    def test_corruption_and_wrong_profile_rejected(self):
        save(self.path,self.records,HASH)
        with self.assertRaises(ValueError): restore(self.dll,self.path,'b'*64)
        envelope=json.loads(self.path.read_text()); envelope['payload']['keys']=[]
        self.path.write_text(json.dumps(envelope))
        with self.assertRaisesRegex(ValueError,'checksum'): restore(self.dll,self.path,HASH)

    def test_failed_replace_preserves_previous_checkpoint(self):
        save(self.path,self.records,HASH); old=self.path.read_bytes()
        with patch('ntbox.checkpoint.os.replace',side_effect=OSError('test failure')):
            with self.assertRaises(OSError): save(self.path,[],HASH)
        self.assertEqual(self.path.read_bytes(),old)
        self.assertEqual(list(self.path.parent.glob('*.tmp')),[])

    def test_deletions_and_recreation_survive(self):
        save(self.path,self.records,HASH); db=restore(self.dll,self.path,HASH)
        for name,args in [('open',[C.c_void_p,C.c_wchar_p,C.c_uint,C.POINTER(C.c_void_p)]),
                          ('delete_value',[C.c_void_p,C.c_void_p,C.c_wchar_p]),
                          ('delete_key',[C.c_void_p,C.c_void_p])]:
            fn=getattr(self.dll,'nb_'+name); fn.restype=C.c_uint; fn.argtypes=args
        try:
            key=C.c_void_p()
            self.assertEqual(self.dll.nb_open(db,'HKEY_CURRENT_USER\\Тест',32,C.byref(key)),0)
            self.assertEqual(self.dll.nb_delete_value(db,key,''),0)
            save(self.path,capture(self.dll,db),HASH)
            second=restore(self.dll,self.path,HASH)
            try:
                actual=capture(self.dll,second)
                values=next(k['values'] for k in actual if k['path'].endswith('Тест'))
                self.assertEqual([v['name'] for v in values],['empty'])
            finally: self.dll.nb_free(second)
            self.assertEqual(self.dll.nb_delete_key(db,key),0)
            save(self.path,capture(self.dll,db),HASH)
            second=restore(self.dll,self.path,HASH)
            try: self.assertFalse(any(k['path'].endswith('Тест') for k in capture(self.dll,second)))
            finally: self.dll.nb_free(second)
        finally: self.dll.nb_free(db)


if __name__=='__main__': unittest.main(verbosity=2)
