import csv
from pathlib import Path
import tempfile
import unittest
from ntbox.pipeline_audit import trace_classes


class PipelineAuditTraceTests(unittest.TestCase):
    def test_class_correlation_keeps_recordings_distinct_and_rejects_reused_pid(self):
        clsid='{88d969c0-f192-11d4-a65f-0040963251e5}'
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'trace.csv'
            def write(rows):
                with path.open('w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.DictWriter(stream,fieldnames=['Process Name','PID','Operation','Path','Result']);writer.writeheader();writer.writerows(rows)
            event={'Process Name':'app.exe','PID':'10','Operation':'RegQueryValue','Path':'HKCR\\Wow6432Node\\CLSID\\'+clsid+'\\InprocServer32\\(Default)','Result':'SUCCESS'}
            write([event])
            report=trace_classes(path,{10},{clsid:'payload/server.dll'},set())
            self.assertEqual(len(report['known_classes_absent_from_capture_activation']),1)
            self.assertFalse(report['view_inferred']);self.assertFalse(report['used_for_automatic_export'])
            self.assertEqual(report['recording_relation'],'separate-recordings-not-merged')
            with self.assertRaisesRegex(ValueError,'absent'):trace_classes(path,{11},{},set())
            write([event,dict(event,**{'Process Name':'registrar.exe'})])
            with self.assertRaisesRegex(ValueError,'multiple process names'):trace_classes(path,{10},{},set())
