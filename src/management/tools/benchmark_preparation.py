"""Compare metadata scanning with an explicit previous scanner on identical synthetic files.

No application launch, real registry read or third-party installation. Reports and
fixtures belong outside the repository; fixtures are retained for inspection.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ntbox.preparation import take_snapshot, save
from ntbox.workspace import require_external


def benchmark(reference, output, *, files=3000, large_mb=128, repeats=3):
    output = require_external(output)
    if output.exists():
        raise ValueError('Benchmark output already exists')
    spec = importlib.util.spec_from_file_location('reference_preparation', reference)
    previous = importlib.util.module_from_spec(spec); spec.loader.exec_module(previous)
    fixture = output / 'fixture'; fixture.mkdir(parents=True)
    for index in range(files):
        path = fixture / ('dir-' + str(index // 100)) / (str(index) + '.bin')
        path.parent.mkdir(exist_ok=True); path.write_bytes(bytes([index % 256]) * 4096)
    with (fixture / 'large.bin').open('xb') as stream:
        block = bytes(range(256)) * 4096
        for _ in range(large_mb):
            stream.write(block)
    scope = dict(file_roots=[str(fixture)], registry_scopes=[])
    def registry(scopes, label):
        return dict(format='ntbox-physical-registry-snapshot',version=1,label=label,roots=[],issues=[],complete=True)
    samples = []; last = {}
    for repeat in range(repeats):
        order = [('sha256', previous.take_snapshot), ('metadata', take_snapshot)]
        if repeat % 2:
            order.reverse()
        for method, scanner in order:
            start = time.perf_counter(); result = scanner(scope, [], reader=registry)
            elapsed = time.perf_counter() - start
            if result['issues']:
                raise ValueError('Unexpected fixture coverage failure')
            last[method] = result
            samples.append(dict(repeat=repeat,method=method,seconds=elapsed))
    signatures = lambda snapshot: {k:(v['directory'],v.get('bytes')) for k,v in snapshot['files'].items()}
    if signatures(last['sha256']) != signatures(last['metadata']):
        raise ValueError('Scanner coverage differs')
    medians = {method:statistics.median(s['seconds'] for s in samples if s['method']==method) for method in last}
    report = dict(format='ntbox-scan-benchmark',version=1,reference=str(reference),fixture=str(fixture),
                  file_count=files+1,file_bytes=files*4096+large_mb*1024*1024,
                  cache='not flushed; files just created; alternating order',
                  synthetic=True,registry_measured=False,same_paths_and_sizes=True,
                  samples=samples,median_seconds=medians,speedup=medians['sha256']/medians['metadata'])
    save(output / 'benchmark.json', report)
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-module',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(benchmark(args.reference_module,args.output),indent=2))
