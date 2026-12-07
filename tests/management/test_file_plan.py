from pathlib import Path
import struct
import tempfile
import unittest
from ntbox.file_plan import compile_redirects,compile_trace


class FilePlanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
    def bundle(self,rules):
        return {'root':self.root,'config':{'redirects':rules}}
    def test_empty_plan(self):
        self.assertEqual(compile_redirects(self.bundle([])),b'NBF1'+struct.pack('<I',0))
    def test_environment_source_is_preserved_for_the_running_user(self):
        plan=compile_redirects(self.bundle([{'source':'%LOCALAPPDATA%/Vendor','target':'state/local/Vendor'}]))
        self.assertEqual(plan[8:2056].decode('utf-16-le').rstrip('\0'),'%LOCALAPPDATA%\\Vendor')
        for source in ('%LOCALAPPDATA%','%LOCALAPPDATA%\\%OTHER%','%BAD NAME%\\Vendor'):
            with self.subTest(source=source),self.assertRaises(ValueError):
                compile_redirects(self.bundle([dict(source=source,target='state')]))
    def test_relative_targets_and_specific_rule_first(self):
        plan=compile_redirects(self.bundle([
            {'source':'C:/Original','target':'state/files'},
            {'source':'C:/Original/deep','target':'state/special'}]))
        self.assertEqual(plan[:8],b'NBF1'+struct.pack('<I',2))
        self.assertEqual(plan[8:2056].decode('utf-16-le').rstrip('\0'),'C:\\Original\\deep')
        self.assertNotIn(str(self.root).encode('utf-16-le'),plan)
    def test_registry_trace_plan_is_independent(self):
        bundle={'root':self.root,'paths':{'logs':self.root/'logs'},
                'config':{'diagnostics':{'registry_trace':'all','registry_trace_max_bytes':8192}}}
        self.assertEqual(struct.unpack_from('<4sIII',compile_trace(bundle,registry=True)),(b'NBR1',2,8192,0))
        self.assertEqual(struct.unpack_from('<4sIII',compile_trace(bundle)),(b'NBT1',0,16777216,0))
    def test_capture_records_successes_even_when_diagnostics_are_off(self):
        bundle={'root':self.root,'paths':{'logs':self.root/'logs'},
                'config':{'application':{'mode':'capture'},'diagnostics':{'file_trace':'off','registry_trace':'failures'}}}
        for registry in (False,True):
            self.assertEqual(struct.unpack_from('<I',compile_trace(bundle,registry=registry),4)[0],2)
    def test_invalid_redirects_are_rejected(self):
        for rule in ({'source':'C:\\Old','target':'../escape'},
                     {'source':'C:\\Old\\*','target':'state'},
                     {'source':'\\\\?\\C:\\Old','target':'state'},
                     {'source':'relative','target':'state'}):
            with self.subTest(rule=rule),self.assertRaises(ValueError):
                compile_redirects(self.bundle([rule]))

    def test_standard_programfiles_x86_variable_is_preserved(self):
        plan=compile_redirects(self.bundle([dict(source=r'%ProgramFiles(x86)%\Vendor',target='App')]))
        self.assertEqual(plan[8:2056].decode('utf-16-le').rstrip('\0'),r'%ProgramFiles(x86)%\Vendor')
    def test_trace_plan_keeps_only_relative_logs_path(self):
        bundle={'root':self.root,'paths':{'logs':self.root/'logs/events'},
                'config':{'diagnostics':{'file_trace':'failures','file_trace_max_bytes':4096}}}
        plan=compile_trace(bundle)
        self.assertEqual(struct.unpack_from('<4sIII',plan),(b'NBT1',1,4096,0))
        self.assertEqual(plan[16:].decode('utf-16-le').rstrip('\0'),'logs/events')
        self.assertNotIn(str(self.root).encode('utf-16-le'),plan)
