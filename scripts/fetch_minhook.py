"""Fetch and verify the pinned MinHook source required by the native build."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'scripts/minhook.lock.json'
VENDOR = ROOT / 'src/runtime/third_party/minhook'


def lock():
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


def verify_source(directory, entries):
    root = directory.resolve()
    for item in entries:
        path = (root / item['path']).resolve()
        if (not path.is_relative_to(root) or not path.is_file() or
                hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']):
            raise ValueError(f"MinHook source missing or checksum mismatch: {item['path']}")


def fetch(archive=None):
    metadata = lock()
    entries = metadata['files']
    if VENDOR.exists():
        verify_source(VENDOR, entries)
        return

    commit = metadata['commit']
    url = f'https://codeload.github.com/TsudaKageyu/minhook/zip/{commit}'
    VENDOR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='minhook-', dir=VENDOR.parent) as temporary:
        temp = Path(temporary)
        if archive is None:
            archive = temp / 'minhook.zip'
            with urlopen(url, timeout=30) as response:
                archive.write_bytes(response.read(8 * 1024 * 1024 + 1))
            if archive.stat().st_size > 8 * 1024 * 1024:
                raise ValueError('Unexpected MinHook archive size')
        stage = temp / 'source'
        stage.mkdir()
        with ZipFile(archive) as package:
            for item in entries:
                name = item['path']
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(package.read(f'minhook-{commit}/{name}'))
        verify_source(stage, entries)
        if VENDOR.exists():
            verify_source(VENDOR, entries)
        else:
            stage.rename(VENDOR)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='Use the official pinned ZIP already downloaded')
    args = parser.parse_args()
    fetch(args.archive)
    print(f"MinHook {lock()['tag']} verified: {VENDOR}")
