"""Run the shared Python/C# tests across component-owned test directories.

Native integration tests are built and run by scripts/build_zig.py.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src/management'))


def run_suite():
    suite = unittest.TestSuite()
    for directory in ('tests/management', 'tests/runtime', 'tests/studio',
                      'tests/cli', 'tests/studio/inspector',
                      'tests/studio/wizard'):
        # Independent loaders allow separate component test roots without making
        # them Python packages or changing their standard unittest test names.
        suite.addTests(unittest.TestLoader().discover(str(ROOT / directory)))
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


def main():
    if os.name != 'nt':
        return run_suite()

    parent = Path(tempfile.gettempdir()).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='ntbox-tests-', dir=parent) as scratch:
        # Keep Python and child processes on the same long, absolute path.
        with patch.object(tempfile, 'tempdir', scratch):
            with patch.dict(os.environ, {'TEMP': scratch, 'TMP': scratch, 'TMPDIR': scratch}):
                return run_suite()


if __name__ == '__main__':
    sys.exit(main())
