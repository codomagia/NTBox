"""Two live client processes exercise the native broker, including x86/x64 restore."""
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[3]
HASH='a'*64
SESSION=os.environ.get('NTBOX_SESSION',uuid.uuid4().hex+uuid.uuid4().hex)
K=C.WinDLL('kernel32',use_last_error=True)
K.CreateFileW.argtypes=[C.c_wchar_p,C.c_uint,C.c_uint,C.c_void_p,C.c_uint,C.c_uint,C.c_void_p]
K.CreateFileW.restype=C.c_void_p
K.WaitNamedPipeW.argtypes=[C.c_wchar_p,C.c_uint]
K.ReadFile.argtypes=K.WriteFile.argtypes=[C.c_void_p,C.c_void_p,C.c_uint,C.POINTER(C.c_uint),C.c_void_p]
K.CloseHandle.argtypes=[C.c_void_p]
class Message(C.Structure):
    _fields_=[('magic',C.c_uint32),('op',C.c_uint32),('view',C.c_uint32),('type',C.c_uint32),('size',C.c_uint32),
              ('path',C.c_wchar*512),('name',C.c_wchar*128),('data',C.c_ubyte*4096),
              ('session',C.c_ubyte*32),('handle',C.c_uint32),('index',C.c_uint32)]

def request(pipe,op,name='',data=b'',view=32,handle=0,index=0,path='HKEY_CURRENT_USER\\BrokerTest',session=SESSION,full=False):
    m=Message(); m.magic=0x3242504e; m.op=op; m.view=view; m.type=3
    m.path=path; m.name=name; m.size=len(data); m.handle=handle; m.index=index
    m.session[:]=bytes.fromhex(session)
    if len(data)>4096: raise ValueError()
    m.data[:len(data)]=data
    deadline=time.monotonic()+10
    while True:
        h=K.CreateFileW(pipe,0xc0000000,0,None,3,0,None)
        if h!=C.c_void_p(-1).value: break
        if time.monotonic()>deadline: raise TimeoutError(C.get_last_error())
        K.WaitNamedPipeW(pipe,100); time.sleep(.01)
    try:
        n=C.c_uint()
        if not K.WriteFile(h,C.byref(m),C.sizeof(m),C.byref(n),None) or n.value!=C.sizeof(m): raise OSError('write')
        if not K.ReadFile(h,C.byref(m),C.sizeof(m),C.byref(n),None) or n.value!=C.sizeof(m): raise OSError('read')
        ack=C.c_ubyte(1); K.WriteFile(h,C.byref(ack),1,C.byref(n),None)
        return m if full else (m.magic,bytes(m.data[:m.size]))
    finally: K.CloseHandle(h)


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.state=Path(self.temp.name)/'state.bin'; self.children=[]
        self.addCleanup(self.cleanup)
    def cleanup(self):
        for p in self.children:
            if p.poll() is None: p.kill()
            p.wait(timeout=5)
    def start(self,arch='x64',identity=HASH):
        pipe='\\\\.\\pipe\\ntbox-test-'+uuid.uuid4().hex
        p=subprocess.Popen([str(ROOT/f'artifacts/runtime/native-zig/{arch}/ntbox_broker.exe'),pipe,str(self.state),identity],
                           creationflags=subprocess.CREATE_NO_WINDOW,env=dict(os.environ,NTBOX_SESSION=SESSION))
        self.children.append(p)
        return pipe,p

    def test_credential_mutation_rolls_back_if_checkpoint_fails(self):
        path = r'HKEY_CURRENT_USER\Software\NTBox\PortableCredentials'
        pipe, process = self.start()
        self.assertEqual(request(pipe, 13, 'fixture', b'old', view=64, path=path)[0], 0)
        before = self.state.read_bytes()
        handle = K.CreateFileW(str(self.state), 0x80000000, 3, None, 3, 0, None)
        self.assertNotEqual(handle, C.c_void_p(-1).value)
        try:
            self.assertNotEqual(request(pipe, 13, 'fixture', b'new', view=64, path=path)[0], 0)
            self.assertEqual(request(pipe, 2, 'fixture', view=64, path=path), (0, b'old'))
            self.assertNotEqual(request(pipe, 14, 'fixture', view=64, path=path)[0], 0)
            self.assertEqual(request(pipe, 2, 'fixture', view=64, path=path), (0, b'old'))
            self.assertEqual(self.state.read_bytes(), before)
        finally:
            K.CloseHandle(handle)
        self.assertEqual(request(pipe, 14, 'fixture', view=64, path=path)[0], 0)
        self.assertEqual(request(pipe, 2, 'fixture', view=64, path=path)[0], 2)
        self.assertEqual(request(pipe, 5)[0], 0)
        self.assertEqual(process.wait(timeout=5), 0)

    def test_concurrent_credential_writes_survive_restart(self):
        from concurrent.futures import ThreadPoolExecutor
        path = r'HKEY_CURRENT_USER\Software\NTBox\PortableCredentials'
        pipe, process = self.start()
        def write(index):
            return request(pipe, 13, f'fixture-{index}', bytes([index]), view=64, path=path)[0]
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(list(pool.map(write, range(8))), [0] * 8)
        self.assertEqual(request(pipe, 5)[0], 0)
        self.assertEqual(process.wait(timeout=5), 0)
        pipe, process = self.start()
        for index in range(8):
            self.assertEqual(request(pipe, 2, f'fixture-{index}', view=64, path=path), (0, bytes([index])))
        self.assertEqual(request(pipe, 5)[0], 0)
        self.assertEqual(process.wait(timeout=5), 0)
    def test_info_wire_layout_bound_handle_and_views(self):
        import struct
        pipe,p=self.start()
        opened=request(pipe,7,full=True); self.assertEqual(opened.magic,0)
        h=opened.handle
        self.assertEqual(request(pipe,1,'value',b'abc',handle=h)[0],0)
        self.assertEqual(request(pipe,7,path=r'HKEY_CURRENT_USER\BrokerTest\child',full=True).magic,0)
        self.assertEqual(request(pipe,7,path=r'HKEY_CURRENT_USER\BrokerTest\other',view=64,full=True).magic,0)
        reply=request(pipe,12,handle=h,full=True)
        self.assertEqual(reply.magic,0); self.assertEqual(reply.size,20)
        self.assertEqual(struct.unpack('<5I',bytes(reply.data[:20])),(1,5,1,5,3))
        self.assertEqual(bytes(reply.data[20:]),bytes(4076))
        self.assertEqual(request(pipe,12)[0],6)
        self.assertEqual(request(pipe,8,handle=h)[0],0)
        self.assertEqual(request(pipe,12,handle=h)[0],6)
        self.assertEqual(request(pipe,5)[0],0); self.assertEqual(p.wait(timeout=5),0)

    def test_two_live_clients_and_native_cross_arch_restart(self):
        pipe,p=self.start('x86')
        clients=[]
        for i in range(2):
            child=subprocess.Popen([sys.executable,__file__,'client',pipe,str(i)],stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW,
                                   env=dict(os.environ,NTBOX_SESSION=SESSION))
            self.children.append(child); clients.append(child)
        for child in clients:
            self.assertEqual(child.stdout.readline().strip(),'READY')
        # Both client processes are still alive; each reads the other's last write.
        for child in clients: self.assertIsNone(child.poll())
        for child in clients: child.stdin.write('go\n'); child.stdin.flush()
        for child in clients:
            out,err=child.communicate(timeout=15); self.assertEqual(child.returncode,0,err); self.assertIn('PASS',out)
        self.assertEqual(request(pipe,3,'client0')[0],0)
        self.assertEqual(request(pipe,5)[0],0); self.assertEqual(p.wait(timeout=5),0)
        pipe,p=self.start('x64')
        self.assertEqual(request(pipe,2,'client0')[0],2)
        self.assertEqual(request(pipe,2,'client1'),(0,b'1:39'))
        self.assertEqual(request(pipe,2,'client1',view=64)[0],2)
        self.assertEqual(request(pipe,5)[0],0); p.wait(timeout=5)
    def test_state_ownership_and_corruption(self):
        pipe,p=self.start(); self.assertEqual(request(pipe,1,'x',b'y')[0],0)
        _,second=self.start(); self.assertEqual(second.wait(timeout=5),66)
        self.assertEqual(request(pipe,5)[0],0); p.wait(timeout=5)
        _,wrong=self.start(identity='b'*64); self.assertEqual(wrong.wait(timeout=5),67)
        blob=bytearray(self.state.read_bytes()); blob[-1]^=1; self.state.write_bytes(blob)
        _,bad=self.start(); self.assertEqual(bad.wait(timeout=5),67)

    def test_session_handles_and_recreation(self):
        pipe,p=self.start()
        self.assertEqual(request(pipe,1,'bad',b'bad',session='0'*64)[0],5)
        opened=request(pipe,7,full=True); self.assertEqual(opened.magic,0); handle=opened.handle
        self.assertEqual(request(pipe,1,'value',b'data',handle=handle)[0],0)
        code='import sys; sys.path.insert(0,sys.argv[1]); from test_broker import request; assert request(sys.argv[2],2,"value",handle=int(sys.argv[3]))[0]==6'
        subprocess.run([sys.executable,'-c',code,str(Path(__file__).parent),pipe,str(handle)],
                       env=dict(os.environ,NTBOX_SESSION=SESSION),check=True,timeout=10,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        item=request(pipe,10,handle=handle,full=True)
        self.assertEqual(item.magic,0); self.assertEqual(item.name,'value')
        child=request(pipe,7,path='HKEY_CURRENT_USER\\BrokerTest\\Child',full=True)
        item=request(pipe,9,handle=handle,full=True)
        self.assertEqual(item.name,'Child')
        self.assertEqual(request(pipe,11,handle=handle)[0],1020)
        self.assertEqual(request(pipe,11,handle=child.handle)[0],0)
        self.assertEqual(request(pipe,11,handle=handle)[0],0)
        fresh=request(pipe,7,full=True)
        self.assertNotEqual(fresh.handle,handle)
        self.assertEqual(request(pipe,2,'value',handle=handle)[0],1018)
        self.assertEqual(request(pipe,2,'value',handle=fresh.handle)[0],2)
        self.assertEqual(request(pipe,8,handle=handle)[0],0)
        self.assertEqual(request(pipe,8,handle=handle)[0],6)
        self.assertEqual(request(pipe,5)[0],0); p.wait(timeout=5)

    def test_stalled_client_times_out(self):
        pipe,p=self.start(); request(pipe,1,'x',b'y')
        deadline=time.monotonic()+5
        while True:
            h=K.CreateFileW(pipe,0xc0000000,0,None,3,0,None)
            if h!=C.c_void_p(-1).value: break
            if time.monotonic()>deadline: self.fail('connect stalled client')
            time.sleep(.01)
        try:
            start=time.monotonic()
            self.assertEqual(request(pipe,2,'x'),(0,b'y'))
            self.assertLess(time.monotonic()-start,5)
        finally: K.CloseHandle(h)
        self.assertEqual(request(pipe,5)[0],0); p.wait(timeout=5)

    def test_native_clients_cross_architecture_and_missing_server(self):
        pipe,p=self.start('x64')
        request(pipe,1,'ready',b'1')
        for arch,mode in [('x86','write'),('x64','read')]:
            exe=ROOT/f'artifacts/runtime/native-zig/{arch}/client_smoke.exe'
            subprocess.run([str(exe),pipe,mode],env=dict(os.environ,NTBOX_SESSION=SESSION),
                           check=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
            subprocess.run([str(exe),pipe,'denied'],env=dict(os.environ,NTBOX_SESSION='0'*64),
                           check=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
            start=time.monotonic()
            subprocess.run([str(exe),pipe+'-missing','timeout'],env=dict(os.environ,NTBOX_SESSION=SESSION),
                           check=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertLess(time.monotonic()-start,2)
        self.assertEqual(request(pipe,5)[0],0); p.wait(timeout=5)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='client':
        pipe,i=sys.argv[2],int(sys.argv[3])
        for n in range(40):
            assert request(pipe,1,f'client{i}',f'{i}:{n}'.encode())[0]==0
        print('READY',flush=True); input()
        assert request(pipe,2,f'client{1-i}')==(0,f'{1-i}:39'.encode())
        print('PASS',flush=True)
    else: unittest.main(verbosity=2)
