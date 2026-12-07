"""Summarize recorded registry calls without launching the application."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.bundle import load
from ntbox.registry_trace import analyze,markdown


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    args=parser.parse_args(); bundle=load(args.config,check_files=False)
    report=analyze(bundle['paths']['logs'].glob('registry-*.jsonl'))
    target=bundle['root']/'.ntbox/reports'; target.mkdir(parents=True,exist_ok=True)
    (target/'registry-trace.json').write_text(json.dumps(report,ensure_ascii=True,indent=2),encoding='utf-8')
    (target/'registry-trace.md').write_text(markdown(report),encoding='utf-8')
    print(f"{report['events']} events, {len(report['missing_candidates'])} missing-registry groups; report: {target/'registry-trace.md'}")
    return 2 if report['issues'] else 0


if __name__=='__main__': sys.exit(main())
