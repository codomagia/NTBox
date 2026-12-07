import json
from pathlib import Path
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from ntbox.bundle import initialize,load
from ntbox.com_plan import compile_com


class ComPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); (self.root/'App').mkdir()
        (self.root/'App/main.exe').write_bytes(b'fixture')
        self.config=initialize(self.root,'App/main.exe','com-fixture')
        self.server=self.root/'App/компонент.dll'
        dos=bytearray(64); dos[:2]=b'MZ'; struct.pack_into('<I',dos,60,64)
        pe=bytearray(24); pe[:4]=b'PE\0\0'; struct.pack_into('<H',pe,4,0x14c); struct.pack_into('<H',pe,22,0x2000)
        self.server.write_bytes(dos+pe)

    def configure(self,entries):
        text=self.config.read_text(encoding='utf-8')
        def toml(value):
            return '{'+', '.join(k+' = '+toml(v) for k,v in value.items())+'}' if isinstance(value,dict) else json.dumps(value,ensure_ascii=False)
        for entry in entries:
            text+='\n[[com.classes]]\n'+''.join(k+' = '+toml(v)+'\n' for k,v in entry.items())
        self.config.write_text(text,encoding='utf-8')

    def entry(self,**changes):
        return dict({'clsid':'{B1B2586D-9D61-49CD-8E22-6EF8D055A409}',
            'server':'App/компонент.dll','threading_model':'Both'},**changes)

    def test_empty_plan_and_relocatable_manifest(self):
        self.assertEqual(compile_com(load(self.config),'x86'),(b'NBC1\0\0\0\0',{}))
        self.configure([self.entry()]); bundle=load(self.config)
        plan,manifests=compile_com(bundle,'x86')
        self.assertEqual(plan[:8],b'NBC1\1\0\0\0'); self.assertEqual(len(plan),8+4112)
        xml=next(iter(manifests.values())); tree=ET.fromstring(xml)
        self.assertEqual(tree.find('{urn:schemas-microsoft-com:asm.v1}file').attrib['name'],'компонент.dll')
        self.assertNotIn(str(self.root).encode(),plan); self.assertNotIn(str(self.root).encode(),xml)
        with self.assertRaisesRegex(ValueError,'architecture'): compile_com(bundle,'x64')

    def test_invalid_ownership_and_threading_policy(self):
        for entry in (self.entry(clsid='bad'),self.entry(server='../escape.dll'),self.entry(threading_model='unknown')):
            with self.subTest(entry=entry):
                original=self.config.read_text(encoding='utf-8')
                try:
                    self.configure([entry])
                    with self.assertRaises(ValueError): load(self.config)
                finally:self.config.write_text(original,encoding='utf-8')

    def test_duplicate_class_is_rejected(self):
        self.configure([self.entry(),self.entry(clsid='b1b2586d9d6149cd8e226ef8d055a409')])
        with self.assertRaisesRegex(ValueError,'Duplicate'): load(self.config)

    def test_explicit_class_limit_1024(self):
        import uuid
        self.configure([self.entry(clsid=str(uuid.UUID(int=i))) for i in range(1,1025)])
        plan,manifests=compile_com(load(self.config),'x86')
        self.assertEqual(struct.unpack_from('<I',plan,4)[0],1024)
        self.assertEqual(len(manifests),1024)
        self.configure([self.entry(clsid=str(uuid.UUID(int=1025)))])
        with self.assertRaisesRegex(ValueError,'1024'):load(self.config)

    def test_corrupt_server_is_rejected_before_packaging(self):
        self.configure([self.entry()])
        raw=bytearray(self.server.read_bytes()); struct.pack_into('<H',raw,86,0)
        self.server.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'DLL flag'): compile_com(load(self.config),'x86')
        self.server.write_bytes(b'not PE')
        with self.assertRaisesRegex(ValueError,'PE DLL'): compile_com(load(self.config),'x86')

    def managed(self):
        return dict(assembly_name='Component',assembly_version='1.2.3.4',class_name='Fixture.Component',runtime_version='v2.0.50727')

    def managed_image(self,flags=1):
        raw=bytearray(512); raw[:88]=self.server.read_bytes()[:88]
        struct.pack_into('<H',raw,70,1)  # number of sections
        struct.pack_into('<H',raw,84,224)
        struct.pack_into('<H',raw,88,0x10b)
        struct.pack_into('<II',raw,88+96+14*8,4096,72)
        struct.pack_into('<IIII',raw,88+224+8,72,4096,72,400)
        struct.pack_into('<I',raw,416,flags)
        self.server.write_bytes(raw)

    def test_managed_anycpu_plan_identity_and_relocation(self):
        self.managed_image(); self.configure([self.entry(managed=self.managed())])
        for arch in ('x86','x64'):
            plan,files=compile_com(load(self.config),arch)
            self.assertEqual(plan[:8],b'NBC2\1\0\0\0');self.assertEqual(len(plan),8+4180)
            manifest=next(v for k,v in files.items() if k.endswith('.manifest'))
            tree=ET.fromstring(manifest);ns='{urn:schemas-microsoft-com:asm.v1}'
            self.assertEqual(tree.find(ns+'clrClass').attrib['name'],'Fixture.Component')
            self.assertNotIn('processorArchitecture',tree.find(ns+'assemblyIdentity').attrib)
            assembly_list=next(v for k,v in files.items() if k.endswith('.assemblies'))
            self.assertIn(b'Component, Version=1.2.3.4, Culture=neutral, PublicKeyToken=null',assembly_list)
            self.assertNotIn(str(self.root).encode(),assembly_list)

    def test_managed_mixed_mode_and_wrong_bitness_rejected(self):
        self.configure([self.entry(managed=self.managed())])
        for flags in (0,3,0x11):
            self.managed_image(flags)
            with self.assertRaisesRegex(ValueError,'pure-IL'):compile_com(load(self.config),'x64')

    def test_managed_policy_validation(self):
        original=self.config.read_text(encoding='utf-8')
        for change in ({'runtime_version':'v99'},{'assembly_version':'1.2'},{'public_key_token':'abc'},{'dependencies':['../escape.dll']},{'class_name':'A\nB'}):
            self.config.write_text(original,encoding='utf-8')
            self.configure([self.entry(managed=dict(self.managed(),**change))])
            with self.assertRaises(ValueError):load(self.config)

    def test_mixed_dependency_requires_matching_machine(self):
        self.managed_image(0)
        dependency=self.root/'App/mixed.dll';dependency.write_bytes(self.server.read_bytes())
        self.managed_image(1)
        managed=dict(self.managed(),dependencies=['App/mixed.dll'])
        self.configure([self.entry(managed=managed)])
        compile_com(load(self.config),'x86')
        with self.assertRaisesRegex(ValueError,'pure-IL'):compile_com(load(self.config),'x64')
