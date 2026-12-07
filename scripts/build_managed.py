"""Build the optional CLR 2-compatible bootstrap with an existing Framework compiler."""
import argparse
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def compiler():
    path=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v2.0.50727/csc.exe'
    if not path.is_file():
        raise ValueError('Existing .NET Framework 2 compiler required; no runtime is installed automatically')
    return path


def build(source=None,output=None):
    source=Path(source or ROOT/'src/runtime/managed/Bootstrap.cs').resolve()
    output=Path(output or ROOT/'artifacts/runtime/managed/ntbox_managed.dll').resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run([str(compiler()),'/nologo','/target:library','/platform:anycpu',
                    '/out:'+str(output),str(source)],check=True)
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(build())
