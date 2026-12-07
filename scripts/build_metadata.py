"""Build the optional preparation-only metadata reader with installed Framework 4."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build(output=None):
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
    if not compiler.is_file():
        raise ValueError('Existing Framework 4 compiler required for managed discovery; nothing is installed')
    output = Path(output or ROOT / 'artifacts/management/metadata/ntbox_metadata.exe').resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(compiler), '/nologo', '/target:exe', '/platform:anycpu',
                    '/out:' + str(output), str(ROOT / 'src/management/csharp/metadata/Metadata.cs')], check=True)
    return output


if __name__ == '__main__':
    print(build())
