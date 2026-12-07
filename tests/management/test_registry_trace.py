import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ntbox.bundle import initialize
from ntbox.registry_trace import analyze,markdown


class RegistryTraceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root=Path(self.temp.name)
    def event(self,view=32,value='',code=2,domain='win32'):
        return {'version':1,'event':'registry','api':'RegQueryValueExW','pid':12,
                'key':'HKEY_CURRENT_USER\\Software\\Sample','value':value,'view':view,'route':'virtual',
                'result':{'domain':domain,'code':code,'success':code==0}}
    def test_identity_keeps_view_default_and_key_operations_separate(self):
        p=self.root/'registry-1.jsonl'
        records=[self.event(),self.event(),self.event(64),self.event(value=None),self.event(code=5),self.event(code=0)]
        p.write_text(''.join(json.dumps(e)+'\n' for e in records),encoding='utf-8')
        report=analyze([p]); self.assertEqual((report['events'],report['failures'],report['successes']),(6,5,1))
        self.assertEqual(len(report['missing_candidates']),3)
        self.assertEqual(report['missing_candidates'][0]['count'],2)
        self.assertEqual(report['other_failures'][0]['code'],5); self.assertIn('View',markdown(report))
    def test_limit_and_bad_utf8_are_reported(self):
        p=self.root/'registry-1.jsonl'
        p.write_bytes(json.dumps({'version':1,'event':'limit','pid':12}).encode()+b'\n\xff\n')
        report=analyze([p]); self.assertTrue(report['incomplete']); self.assertEqual(len(report['issues']),1)
    def test_cli_preserves_native_missing_status(self):
        (self.root/'app.exe').write_bytes(b'not executable'); config=initialize(self.root,'app.exe','trace')
        logs=self.root/'.ntbox/logs'; logs.mkdir()
        (logs/'registry-1.jsonl').write_text(json.dumps(self.event(code=0xc0000034,domain='ntstatus'))+'\n',encoding='utf-8')
        tool=Path(__file__).resolve().parents[2]/'src/management/tools/analyze_registry_trace.py'
        result=subprocess.run([sys.executable,str(tool),'--config',str(config)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        report=json.loads((self.root/'.ntbox/reports/registry-trace.json').read_text())
        self.assertEqual(report['missing_candidates'][0]['code'],0xc0000034)
