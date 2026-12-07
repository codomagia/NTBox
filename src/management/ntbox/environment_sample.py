"""Fingerprint trace resources on two machines; never infer ownership from presence alone."""
from datetime import datetime, timezone
import hashlib
import re
from pathlib import Path
from ntbox.capture_export import HostRegistry, no_reparse
from ntbox.capture_inventory import file_identity
from ntbox.registry_snapshot import UncoveredRegistryResource


def sample(inventory, inventory_hash, label, registry=None,*,files=True):
    if not isinstance(inventory,dict) or inventory.get('purpose') != 'capture-resource-review':
        raise ValueError('Expected Capture inventory')
    if type(inventory.get('trace_incomplete')) is not bool or not isinstance(inventory.get('resources'),list):
        raise ValueError('Invalid Capture inventory structure')
    if not isinstance(label,str) or not label.strip():raise ValueError('Nonempty sample label required')
    if not valid_hash(inventory_hash):raise ValueError('Expected inventory SHA-256')
    report = dict(format='ntbox-environment-sample', version=1, label=label,
                  inventory_sha256=inventory_hash, trace_incomplete=inventory['trace_incomplete'],
                  taken_utc=datetime.now(timezone.utc).isoformat(), resources=[],
                  timing='read-time-not-trace-time', scope='exact-traced-resources-only')
    for index, resource in enumerate(inventory['resources']):
        if not isinstance(resource,dict) or resource.get('kind') not in ('file','registry','com'):
            raise ValueError('Invalid inventory resource kind')
        if any(type(resource.get(name)) is not bool for name in ('identity_complete','observed_successfully')):
            raise ValueError('Invalid inventory observation flags')
        item = dict(resource=index, identity={k: resource[k] for k in ('kind','key','value','view','path','clsid') if k in resource})
        report['resources'].append(item)
        if not resource['identity_complete'] or not resource['observed_successfully']:
            item.update(status='review', reason='incomplete-identity-or-no-success'); continue
        kind = resource['kind']
        if kind=='file' and not files:
            item.update(status='review',reason='file-bytes-not-in-registry-snapshot');continue
        if kind == 'com':
            item.update(status='review', reason='activation-is-not-a-registry-or-file-fingerprint'); continue
        if kind == 'registry' and (resource['key'].startswith('HKEY_CLASSES_ROOT\\') or resource['value'] is None):
            item.update(status='review', reason='merged-HKCR-or-key-metadata-needs-physical-values'); continue
        if kind == 'registry' and (type(resource['view']) is not int or resource['view'] not in (32,64)):
            item.update(status='review', reason='explicit-registry-view-required'); continue
        if kind == 'file' and resource['pattern']:
            item.update(status='review', reason='file-pattern'); continue
        try:
            if kind == 'registry':
                if registry is None: registry = HostRegistry()
                value_type, raw = registry.read(resource['key'], resource['view'], resource['value'])
                item.update(status='value', type=value_type, bytes=len(raw),
                            sha256=hashlib.sha256(raw).hexdigest(), data_hex=raw.hex())
            elif kind == 'file':
                normalized = file_identity(resource['path'])
                if normalized is None: raise ValueError('Invalid file identity')
                path = Path(normalized)
                if not path.exists():
                    # stat distinguishes missing from errors suppressed by exists().
                    path.stat()
                no_reparse(path)
                before = path.stat()
                if path.is_dir():
                    item.update(status='review', reason='directory-presence-does-not-cover-contents'); continue
                if not path.is_file(): raise ValueError('Not a regular file')
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                after = path.stat()
                if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
                    raise ValueError('File changed during sampling')
                item.update(status='file', bytes=after.st_size, sha256=digest)
            else: raise ValueError('Unsupported resource kind')
        except OSError as exc:
            code = getattr(exc, 'winerror', None) or exc.errno
            item.update(status='missing' if code in (2,3) else 'error', code=code, reason=str(exc))
        except UncoveredRegistryResource as exc:
            item.update(status='review',reason=str(exc))
        except ValueError as exc:
            item.update(status='error', reason=str(exc))
    return report


def valid_hash(value):
    return isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) is not None


def validate_sample(report):
    if not isinstance(report,dict) or report.get('format')!='ntbox-environment-sample' or type(report.get('version')) is not int or report['version']!=1:
        raise ValueError('Expected environment sample version 1')
    if not valid_hash(report.get('inventory_sha256')) or type(report.get('trace_incomplete')) is not bool:
        raise ValueError('Invalid sample inventory hash or completeness flag')
    if not isinstance(report.get('label'),str) or not report['label'].strip() or not isinstance(report.get('resources'),list):
        raise ValueError('Invalid sample label or resources')
    for index,row in enumerate(report['resources']):
        if not isinstance(row,dict) or type(row.get('resource')) is not int or row['resource']!=index:
            raise ValueError('Invalid sample resource index')
        identity=row.get('identity')
        if not isinstance(identity,dict) or identity.get('kind') not in ('file','registry','com'):
            raise ValueError('Invalid sample identity')
        status=row.get('status')
        if status not in ('file','value','missing','error','review'):raise ValueError('Invalid sample status')
        if status in ('file','value'):
            if type(row.get('bytes')) is not int or row['bytes']<0 or not valid_hash(row.get('sha256')):
                raise ValueError('Invalid sample fingerprint')
            if status=='file':
                if identity['kind']!='file' or file_identity(identity.get('path')) is None:raise ValueError('Invalid file fingerprint identity')
            else:
                if identity['kind']!='registry' or identity.get('view') not in (32,64) or type(identity.get('view')) is not int or not isinstance(identity.get('value'),str):
                    raise ValueError('Invalid registry fingerprint identity')
                key=identity.get('key')
                if not isinstance(key,str) or not key.startswith(('HKEY_CURRENT_USER\\','HKEY_LOCAL_MACHINE\\')):
                    raise ValueError('Physical registry identity required')
                if type(row.get('type')) is not int or not 0<=row['type']<=0xffffffff or not isinstance(row.get('data_hex'),str):
                    raise ValueError('Invalid registry bytes/type')
                try:raw=bytes.fromhex(row['data_hex'])
                except ValueError:raise ValueError('Invalid registry bytes') from None
                if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:
                    raise ValueError('Registry sample bytes do not match fingerprint')
        elif status=='missing' and (type(row.get('code')) is not int or row['code'] not in (2,3)):
            raise ValueError('Missing status requires a not-found code')
        elif status in ('error','review') and (not isinstance(row.get('reason'),str) or not row['reason']):
            raise ValueError('Review/error status requires a reason')


def compare(baseline, working):
    for report in (baseline, working):
        validate_sample(report)
    if baseline['inventory_sha256'] != working['inventory_sha256']:
        raise ValueError('Samples must use the exact same trace inventory')
    if len(baseline['resources']) != len(working['resources']):
        raise ValueError('Resource lists differ')
    results = []
    incomplete = baseline['trace_incomplete'] or working['trace_incomplete']
    for left, right in zip(baseline['resources'], working['resources']):
        if (left['resource'],left['identity']) != (right['resource'],right['identity']):
            raise ValueError('Resource identities differ')
        decision, reason = 'review', 'not-comparable'
        if incomplete:
            reason = 'incomplete-trace'
        elif right['status'] in ('file','value'):
            if left['status'] == 'missing':
                decision, reason = 'virtualize-candidate', 'absent-from-baseline'
            elif left['status'] == right['status']:
                signature = lambda r:(r.get('type'),r['bytes'],r['sha256'])
                decision, reason = ('host-candidate','identical-bytes-and-type') if signature(left)==signature(right) else ('virtualize-candidate','different-bytes-or-type')
        results.append(dict(resource=left['resource'],identity=left['identity'],decision=decision,
                            reason=reason,baseline=left,working=right))
    from collections import Counter
    return dict(format='ntbox-environment-diff',version=1,baseline_label=baseline['label'],
                working_label=working['label'],inventory_sha256=baseline['inventory_sha256'],
                baseline_cleanliness='user-supplied-not-detected',automatic_routing_applied=False,
                trace_incomplete=incomplete,
                summary=dict(Counter(r['decision'] for r in results)),resources=results)
