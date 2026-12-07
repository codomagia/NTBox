from pathlib import Path
import tempfile
import unittest
from ntbox.resource_audit import inventory, compare


class ResourceAuditTests(unittest.TestCase):
    def test_hashes_include_ignored_files_and_preserve_both_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for side in ('reference', 'payload'):
                (root/side/'App').mkdir(parents=True)
                (root/side/'App/same.dll').write_bytes(b'same')
                (root/side/'App/different.dll').write_bytes(side.encode())
            (root/'reference/App/only.dll').write_bytes(b'reference')
            (root/'payload/App/extra.dll').write_bytes(b'payload')
            left, right = inventory(root/'reference'), inventory(root/'payload')
            report = compare(left, right)
            self.assertEqual(report['summary'], dict(identical=1,different=1,reference_only=1,payload_only=1))
            self.assertEqual(inventory(root/'reference'), left)
            self.assertEqual(inventory(root/'payload'), right)
            with self.assertRaises(ValueError): inventory(root/'payload', ['../reference'])
