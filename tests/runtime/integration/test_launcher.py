import ctypes as C
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import unittest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'src/management'))
from ntbox.bundle import initialize
from tools.package_lifecycle import package
K=C.WinDLL('kernel32',use_last_error=True)
K.OpenProcess.argtypes=[C.c_uint,C.c_int,C.c_uint]; K.OpenProcess.restype=C.c_void_p
K.WaitForSingleObject.argtypes=[C.c_void_p,C.c_uint]
K.CloseHandle.argtypes=[C.c_void_p]
K.CreateFileW.argtypes=[C.c_wchar_p,C.c_uint,C.c_uint,C.c_void_p,C.c_uint,C.c_uint,C.c_void_p]
K.CreateFileW.restype=C.c_void_p


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
    def bundle(self,arch,linger=False):
        root=self.base/arch; (root/'App').mkdir(parents=True)
        shutil.copy2(ROOT/f'artifacts/runtime/native-zig/{arch}/lifecycle_app.exe',root/'App/test.exe')
        config=initialize(root,'App/test.exe','test')
        text=config.read_text(encoding='utf-8').replace('arguments = []',
            'arguments = '+json.dumps(['--linger'] if linger else ['space value','quote"inside','tail\\',''],ensure_ascii=False))
        config.write_text(text,encoding='utf-8'); package(config,arch)
        return root
    def run_start(self,root,*args):
        return subprocess.run([str(root/'Start.exe'),*args],cwd=self.base,timeout=15,
            capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    def test_native_lifecycle_relocation_and_children(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root=self.bundle(arch); moved=self.base/('Перенесённая папка '+arch)
                shutil.move(root,moved)
                result=self.run_start(moved,'--lifecycle-test')
                self.assertEqual(result.returncode,23,result.stderr)
                lines=(moved/'App/observed.txt').read_text(encoding='utf-8-sig').splitlines()
                self.assertIn('cwd='+str(moved/'App'),lines)
                self.assertEqual([s for s in lines if s.startswith('arg=')],
                    ['arg=space value','arg=quote"inside','arg=tail\\','arg='])
                pid=int(next(s[6:] for s in lines if s.startswith('child=')))
                h=K.OpenProcess(0x100000,False,pid)
                if h:
                    try: self.assertEqual(K.WaitForSingleObject(h,3000),0)
                    finally: K.CloseHandle(h)
                state=moved/'.ntbox/state/lifecycle-registry.bin'
                self.assertEqual(state.read_bytes()[:4],b'NBS1')
                self.assertEqual(self.run_start(moved,'--lifecycle-test').returncode,23)
    def test_refuses_normal_launch_and_stale_config(self):
        root=self.bundle('x64')
        self.assertEqual(self.run_start(root,'--invalid-launcher-option').returncode,64)
        report=json.loads((root/'.ntbox/reports/launcher-last.json').read_text())
        self.assertEqual(report['exit_code'],64)
        self.assertFalse((root/'App/observed.txt').exists())
        with (root/'ntbox.toml').open('a') as stream: stream.write('\n# changed\n')
        self.assertEqual(self.run_start(root,'--lifecycle-test').returncode,66)
        self.assertEqual(json.loads((root/'.ntbox/reports/launcher-last.json').read_text())['exit_code'],66)
        self.assertFalse((root/'App/observed.txt').exists())
    def test_missing_application_cleans_broker(self):
        root=self.bundle('x64'); (root/'App/test.exe').unlink()
        self.assertEqual(self.run_start(root,'--lifecycle-test').returncode,71)
        # A second launch can own the same state file: previous broker is gone.
        self.assertEqual(self.run_start(root,'--lifecycle-test').returncode,71)
    def test_corrupt_plan(self):
        root=self.bundle('x64'); (root/'.ntbox/launch.bin').write_bytes(b'bad')
        self.assertEqual(self.run_start(root,'--lifecycle-test').returncode,65)

    def test_waits_for_previous_state_owner_to_finish(self):
        for arch in ('x86','x64'):
            with self.subTest(arch=arch):
                root=self.bundle(arch)
                state=root/'.ntbox/state';state.mkdir(exist_ok=True)
                lock=K.CreateFileW(str(state/'lifecycle-registry.bin.lock'),0xc0000000,0,None,4,0x80,None)
                self.assertNotEqual(lock,C.c_void_p(-1).value)
                release=threading.Timer(.7,lambda:K.CloseHandle(lock));release.start()
                try:
                    result=self.run_start(root,'--lifecycle-test')
                finally:release.join()
                self.assertEqual(result.returncode,23,result.stderr)
                self.assertTrue((root/'App/observed.txt').is_file())

    def test_shutdown_longer_than_old_fifteen_second_limit(self):
        root=self.bundle('x64')
        state=root/'.ntbox/state';state.mkdir(exist_ok=True)
        lock=K.CreateFileW(str(state/'lifecycle-registry.bin.lock'),0xc0000000,0,None,4,0x80,None)
        self.assertNotEqual(lock,C.c_void_p(-1).value)
        release=threading.Timer(16,lambda:K.CloseHandle(lock));release.start()
        try:
            result=subprocess.run([str(root/'Start.exe'),'--lifecycle-test'],cwd=self.base,
                                  timeout=25,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        finally:release.join()
        self.assertEqual(result.returncode,23,result.stderr)
        self.assertTrue((root/'App/observed.txt').is_file())

    def test_launcher_termination_kills_descendants(self):
        root=self.bundle('x64',linger=True)
        # Give the GUI launcher redirected streams so its console fixture
        # can run without allocating a terminal window.
        p=subprocess.Popen([str(root/'Start.exe'),'--lifecycle-test'],
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+5
            observed=root/'App/observed.txt'
            while time.monotonic()<deadline:
                if observed.exists():
                    lines=observed.read_text(encoding='utf-8-sig').splitlines()
                    if any(s.startswith('child=') for s in lines): break
                time.sleep(.02)
            else: self.fail('Fixture did not start')
            pid=int(next(s[6:] for s in lines if s.startswith('child=')))
            h=K.OpenProcess(0x100000,False,pid)
            self.assertTrue(h)
            try:
                self.assertEqual(K.WaitForSingleObject(h,0),258)
                p.kill(); p.wait(timeout=5)
                self.assertEqual(K.WaitForSingleObject(h,3000),0)
            finally: K.CloseHandle(h)
        finally:
            if p.poll() is None: p.kill()
            p.communicate(timeout=5)


if __name__=='__main__': unittest.main(verbosity=2)
