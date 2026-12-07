import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ntbox.bundle import initialize
from ntbox.file_trace import analyze,markdown


class FileTraceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
    def event(self,code=2,domain='win32',success=False):
        return {'version':1,'event':'file','pid':12,'api':'Open','phase':'call',
                'paths':[{'requested':'C:\\missing\n|[x]','resolved':'D:\\portable\\missing','route':'redirect'}],
                'result':{'domain':domain,'success':success,'code':code}}
    def test_groups_missing_candidates_and_preserves_other_errors(self):
        p=self.root/'files-test.jsonl'
        rows=[self.event(),self.event(),self.event(5),self.event(0xc000003a,'ntstatus'),self.event(0,'win32',True)]
        p.write_text(''.join(json.dumps(e)+'\n' for e in rows),encoding='utf-8')
        report=analyze([p])
        self.assertEqual((report['events'],report['failures'],report['successes']),(5,4,1))
        self.assertEqual([r['count'] for r in report['missing_candidates']],[2,1])
        self.assertEqual(report['other_failures'][0]['code'],5)
        self.assertFalse(report['incomplete']); self.assertIn('\\|\\[x\\]',markdown(report))
    def test_limit_and_partial_line_mark_report_incomplete(self):
        p=self.root/'files-test.jsonl'
        p.write_bytes((json.dumps({'version':1,'event':'limit','pid':12})+'\n').encode()+b'\xff\n{"incomplete":')
        report=analyze([p]); self.assertTrue(report['incomplete'])
        self.assertEqual(len(report['limits']),1); self.assertEqual(report['issues'][0]['line'],2)
        self.assertEqual(report['issues'][1]['line'],3)
    def test_cli_creates_report_without_launching_app(self):
        (self.root/'test.exe').write_bytes(b'not executable')
        config=initialize(self.root,'test.exe','trace-fixture')
        logs=self.root/'.ntbox/logs'; logs.mkdir()
        event=self.event(); event['paths'][0]['requested']+='\ud800'
        (logs/'files-1.jsonl').write_text(json.dumps(event)+'\n',encoding='utf-8')
        tool=Path(__file__).resolve().parents[2]/'src/management/tools/analyze_file_trace.py'
        result=subprocess.run([sys.executable,str(tool),'--config',str(config)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        report=json.loads((self.root/'.ntbox/reports/file-trace.json').read_text(encoding='utf-8'))
        self.assertEqual(report['events'],1)
        self.assertEqual(report['missing_candidates'][0]['paths'][0]['requested'],event['paths'][0]['requested'])
