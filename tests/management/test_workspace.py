import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.workspace import locations,require_external
from tools.deploy_runtime import deploy


def pe(marker,machine=0x14c):
    data=bytearray(70);data[:2]=b'MZ';struct.pack_into('<I',data,60,64)
    data[64:68]=b'PE\0\0';struct.pack_into('<H',data,68,machine)
    return bytes(data)+marker


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name=='nt':
            from scripts.build_operations import build
            build()

    def test_resource_tools_refuse_repository_output_before_creating_anything(self):
        from ntbox.workspace import ROOT
        from tools.package_manual import create
        from tools.package_lifecycle import package
        from tools.prepare_diagnostic_bundle import prepare as diagnostic
        from tools.prepare_profile import prepare as import_resources
        target=ROOT/'dist/must-not-be-created'
        for operation in (lambda:create('missing.toml',target),
                lambda:package(target/'ntbox.toml'),
                lambda:diagnostic('missing.toml',target),
                lambda:import_resources(Path('missing'),Path('missing.reg'),target)):
            with self.assertRaisesRegex(ValueError,'outside'):operation()
        self.assertFalse(target.exists())

    def test_layout_and_resolved_repository_guard(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)/'Development';root.mkdir()
            with patch('ntbox.workspace.ROOT', root), patch('ntbox.workspace.os') as workspace_os:
                workspace_os.environ = {}
                result=locations()
                self.assertEqual(result['laboratory'],root.parent/'Lab')
                self.assertEqual(result['portables'],root.parent/'Portables')
                for path in (root,root/'dist/candidate',root/'examples/../assets'):
                    with self.assertRaisesRegex(ValueError,'outside'):require_external(path)
                self.assertEqual(require_external(root.parent/'Portables/Test'),root.parent/'Portables/Test')

    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=Path(temp.name);self.dev=self.base/'Development';self.dev.mkdir()
        self.bundle=self.base/'Portables/Test';(self.bundle/'App').mkdir(parents=True)
        (self.bundle/'App/main.exe').write_bytes(pe(b'application'))
        config=initialize(self.bundle,'App/main.exe','fixture')
        plan=self.bundle/'.ntbox/launch.bin'
        plan.write_bytes(b'NBL1'+struct.pack('<I',3)+hashlib.sha256(config.read_bytes()).digest())
        (self.bundle/'.ntbox/processes.bin').write_bytes(b'NBP1'+struct.pack('<II',1,0)+hashlib.sha256(config.read_bytes()).digest())
        (self.bundle/'.ntbox/credentials.bin').write_bytes(b'NBK1'+struct.pack('<II',0,zlib.crc32(bytes(4)))+hashlib.sha256(config.read_bytes()).digest())
        (self.bundle/'.ntbox/runtime').mkdir()
        for name in ('Start.exe','.ntbox/runtime/ntbox_runtime.dll','.ntbox/runtime/ntbox_broker.exe','NTBox Studio UI.exe'):
            (self.bundle/name).write_bytes(pe(b'original'))
        (self.bundle/'state').mkdir();(self.bundle/'state/user.bin').write_bytes(b'user data')
        (self.dev/'artifacts/runtime/native-zig/x86').mkdir(parents=True);(self.dev/'artifacts/studio/previous-ui').mkdir(parents=True)
        for name in ('Start.exe','ntbox_runtime.dll','ntbox_broker.exe'):
            (self.dev/'artifacts/runtime/native-zig/x86'/name).write_bytes(pe(b'updated'))
        (self.dev/'artifacts/studio/previous-ui/NTBox Studio UI.exe').write_bytes(pe(b'new UI'))

    def contents(self):
        return {p.relative_to(self.bundle).as_posix():p.read_bytes() for p in self.bundle.rglob('*') if p.is_file()}

    @unittest.skipUnless(os.name=='nt','Windows CLI')
    def test_standalone_update_kit_remains_usable_without_component_directories(self):
        import json
        import shutil
        import subprocess
        from tools.deploy_runtime import CLI
        kit=self.base/'Standalone update kit';native=kit/'runtime/x86';native.mkdir(parents=True)
        for source in (self.dev/'artifacts/runtime/native-zig/x86').iterdir():
            shutil.copy2(source,native/source.name)
        shutil.copy2(self.dev/'artifacts/studio/previous-ui/NTBox Studio UI.exe',kit/'NTBox Studio UI.exe')
        before=self.contents()
        command=[str(CLI),'update','--bundle',str(self.bundle),'--source',str(kit),'--no-history']
        for apply in (False,True):
            run=subprocess.run(command+(['--apply'] if apply else []),capture_output=True,encoding='utf-8',timeout=15)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            result=json.loads(run.stdout)['result'];self.assertEqual(result['applied'],apply)
            if not apply:self.assertEqual(self.contents(),before)
        updated={item['path'] for item in result['files']};after=self.contents()
        self.assertEqual(len(updated),3)
        for path,data in before.items():
            if path not in updated:self.assertEqual(after[path],data,path)

    @unittest.skipUnless(os.name=='nt','Windows CLI')
    def test_preview_then_binary_update_preserves_profile_plans_payload_and_state(self):
        before=self.contents()
        with patch('tools.deploy_runtime.ROOT',self.dev):
            report=deploy(self.bundle,'x86');self.assertFalse(report['applied'])
            self.assertEqual(self.contents(),before)
            report=deploy(self.bundle,'x86',apply=True)
        updated={entry['path'] for entry in report['files']}
        self.assertEqual(len(updated),3)
        after=self.contents()
        for path,data in before.items():
            if path not in updated:self.assertEqual(after[path],data,path)
        self.assertEqual(after['NTBox Studio UI.exe'],before['NTBox Studio UI.exe'])
        self.assertEqual(list(self.bundle.glob('.ntbox-update-*')),[])

    @unittest.skipUnless(os.name=='nt','Windows CLI')
    def test_failed_update_restores_preceding_replacements(self):
        before=self.contents()
        locked=self.bundle/'.ntbox/runtime/ntbox_runtime.dll'
        with locked.open('rb'),patch('tools.deploy_runtime.ROOT',self.dev):
            with self.assertRaises(ValueError):deploy(self.bundle,'x86',apply=True)
        self.assertEqual(self.contents(),before)
        self.assertEqual(list(self.bundle.glob('.ntbox-update-*')),[])

    @unittest.skipUnless(os.name=='nt','Windows CLI')
    def test_stale_profile_and_wrong_architecture_rejected_before_write(self):
        with patch('tools.deploy_runtime.ROOT',self.dev):
            before=self.contents()
            with self.assertRaisesRegex(ValueError,'architecture mismatch'):deploy(self.bundle,'x64',apply=True)
            self.assertEqual(self.contents(),before)
            config=self.bundle/'ntbox.toml';config.write_bytes(config.read_bytes()+b'\n# external change\n')
            before=self.contents()
            with self.assertRaisesRegex(ValueError,'launch plan'):deploy(self.bundle,'x86',apply=True)
            self.assertEqual(self.contents(),before)

    @unittest.skipUnless(os.name=='nt','Windows CLI')
    def test_report_write_failure_restores_binaries_and_previous_report(self):
        output=self.bundle/'.ntbox/reports/runtime-update.json'
        output.parent.mkdir();output.write_bytes(b'previous report')
        before=self.contents()
        with output.open('rb'),patch('tools.deploy_runtime.ROOT',self.dev):
            with self.assertRaises(ValueError):deploy(self.bundle,'x86',apply=True)
        self.assertEqual(self.contents(),before)
