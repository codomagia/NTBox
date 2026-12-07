"""Offline Procmon CSV comparison, independent of the NTBox injected runtime."""
import csv
import hashlib
from pathlib import Path


REQUIRED = ('Time of Day', 'Process Name', 'PID', 'Operation', 'Path', 'Result', 'Detail')
FILE_OPERATIONS = frozenset(('CreateFile', 'ReadFile', 'WriteFile', 'CloseFile',
                            'QueryDirectory', 'Load Image', 'FlushBuffersFile',
                            'FileSystemControl', 'DeviceIoControl', 'LockFile', 'UnlockFile',
                            'QueryOpen', 'CreateFileMapping', 'UnlockFileSingle',
                            'QueryRemoteProtocolInformation', 'QueryStatInformation',
                            'SetStorageReservedIdInformation', 'SetDispositionInformationEx'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(path, root=None):
    """Only explicit app-root aliases; keep registry paths and WOW6432Node distinct."""
    value = path.replace('/', '\\').casefold()
    if root:
        prefix = str(root).replace('/', '\\').rstrip('\\').casefold()
        if value == prefix or value.startswith(prefix + '\\'):
            value = '${app}' + value[len(prefix):]
    return value


def kind(operation):
    if operation.startswith('Reg'):
        return 'registry'
    if (operation in FILE_OPERATIONS or operation.startswith(('IRP_MJ_', 'FASTIO_'))
            or operation.startswith(('Query', 'Set')) and operation.endswith(('File', 'Volume'))):
        return 'file'
    return 'other'


def analyze(path, pids, *, app_root=None, encoding=None, max_rows=500000):
    path = Path(path)
    if not pids or any(type(pid) is not int or pid <= 0 for pid in pids):
        raise ValueError('Select explicit positive PIDs from this recording, including required children')
    if max_rows <= 0:
        raise ValueError('max_rows must be positive')
    before = digest(path)
    if encoding is None:
        with path.open('rb') as stream:
            encoding = 'utf-16' if stream.read(2) in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'
    report = dict(version=1, source=dict(path=str(path), sha256=before, encoding=encoding),
                  selected_pids=sorted(set(pids)), app_root=app_root, rows=0, selected_events=0,
                  processes=[], resources=[], issues=[], capture_completeness='unknown',
                  registry_view='unknown; explicit WOW6432Node path segments are preserved',
                  exportable=False)
    groups, processes, seen = {}, set(), set()
    with path.open('r', encoding=encoding, errors='strict', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        header = reader.fieldnames
        if not header or len(header) != len(set(header)) or any(x not in header for x in REQUIRED):
            raise ValueError('Expected English Procmon CSV columns: ' + ', '.join(REQUIRED))
        try:
            for row in reader:
                if report['rows'] >= max_rows:
                    report['issues'].append(dict(line=reader.line_num, error='Row limit reached; input not fully analyzed'))
                    break
                report['rows'] += 1
                line = reader.line_num
                if None in row or any(row[x] is None for x in header):
                    report['issues'].append(dict(line=line, error='CSV field count differs from header'))
                    continue
                try:
                    pid = int(row['PID'])
                    if pid < 0:
                        raise ValueError()
                except ValueError:
                    report['issues'].append(dict(line=line, error='Invalid PID'))
                    continue
                if pid not in pids:
                    continue
                seen.add(pid)
                if not row['Operation'] or not row['Result'] or not row['Process Name']:
                    report['issues'].append(dict(line=line, error='Empty operation/result/process'))
                    continue
                report['selected_events'] += 1
                processes.add((pid, row['Process Name']))
                category = kind(row['Operation'])
                normalized = identity(row['Path'], app_root if category == 'file' else None)
                key = (category, normalized, row['Operation'])
                group = groups.setdefault(key, dict(kind=category, identity=normalized,
                    operation=row['Operation'], count=0, results={}, examples=[]))
                group['count'] += 1
                result = row['Result']
                group['results'][result] = group['results'].get(result, 0) + 1
                if len(group['examples']) < 3:
                    group['examples'].append(dict(line=line, pid=pid, time=row['Time of Day'],
                        path=row['Path'], result=result, detail=row['Detail']))
        except csv.Error as error:
            report['issues'].append(dict(line=reader.line_num, error=str(error)))
    if digest(path) != before:
        raise ValueError('Input changed while reading: ' + str(path))
    for pid in sorted(set(pids) - seen):
        report['issues'].append(dict(error='Selected PID absent from recording', pid=pid))
    report['processes'] = [dict(pid=pid, name=name) for pid, name in sorted(processes)]
    for pid in sorted(seen):
        if sum(p == pid for p, _ in processes) > 1:
            report['issues'].append(dict(error='PID has multiple process names; narrow the recording', pid=pid))
    report['resources'] = [groups[k] for k in sorted(groups)]
    report['analysis_incomplete'] = bool(report['issues'])
    return report


def compare(baseline, portable):
    def index(report):
        return {(r['kind'], r['identity'], r['operation']): r for r in report['resources']}
    left, right = index(baseline), index(portable)
    differences = []
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key)
        if a is None:
            reason = 'portable_only'
        elif b is None:
            reason = 'baseline_only'
        elif a['results'] == b['results']:
            continue
        elif a['results'].get('SUCCESS', 0) and not b['results'].get('SUCCESS', 0):
            reason = 'baseline_success_without_portable_success'
        else:
            reason = 'result_or_count_difference'
        differences.append(dict(reason=reason, kind=key[0], identity=key[1], operation=key[2],
                                baseline=a, portable=b, decision='review'))
    return dict(version=1, baseline=baseline, portable=portable, differences=differences,
                analysis_incomplete=baseline['analysis_incomplete'] or portable['analysis_incomplete'],
                cause_proven=False, exportable=False)


def markdown(report):
    def cell(value):
        return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace(
            '\\', '\\\\').replace('|', '\\|').replace('[', '\\[').replace(']', '\\]').replace(
            '\n', '\\n').replace('\r', '\\r')
    lines = ['# Independent trace comparison', '',
             'Differences are review candidates, not proven causes or an import plan.',
             'Capture completeness and registry views are unknown. Keep the original PML.', '',
             '| Candidate | Kind | Operation | Path |', '| --- | --- | --- | --- |']
    for item in report['differences']:
        lines.append('| ' + ' | '.join(cell(item[k]) for k in ('reason', 'kind', 'operation', 'identity')) + ' |')
    if report['analysis_incomplete']:
        lines += ['', 'Analysis is incomplete. Inspect issues in the JSON report.']
    return '\n'.join(lines) + '\n'
