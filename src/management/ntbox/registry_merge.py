"""Merge immutable registry resources by exact physical key/name identity."""
def merge(base,captured,view,*,prefer_captured_classes=False):
    if type(view) is not int or view not in (32,64) or captured.get('view')!=view:
        raise ValueError('Captured registry view must match the explicit target view')
    keys={};overrides=[];retired=[];physical=set()
    if prefer_captured_classes:
        from ntbox.com_registry import SERVER_KEY
        for key in captured['keys']:
            match=SERVER_KEY.fullmatch(key['path'])
            if match and match[1].casefold()!='hkey_classes_root' and any(v['name']=='' and v['type'] in (1,2) and v['data_hex'] for v in key['values']):
                physical.add(match[3].casefold())
    for source,snapshot in (('base',base),('captured',captured)):
        if snapshot.get('format')!='ntbox-registry-snapshot' or snapshot.get('version')!=1:
            raise ValueError('Expected lossless registry snapshot version 1')
        for key in snapshot['keys']:
            if source=='base' and prefer_captured_classes:
                parts=key['path'].split('\\')
                if parts[0].casefold()=='hkey_classes_root':
                    tail=parts[1:]
                    if tail and tail[0].casefold()=='wow6432node':tail=tail[1:]
                    if len(tail)>=2 and tail[0].casefold()=='clsid' and tail[1].casefold() in physical:
                        retired.append(key['path']);continue
            record=keys.setdefault(key['path'].casefold(),dict(path=key['path'],values={}))
            for value in key['values']:
                identity=value['name'].casefold();before=record['values'].get(identity)
                if source=='captured' and before is not None and (before['type'],before['data_hex'])!=(value['type'],value['data_hex']):
                    overrides.append(dict(key=key['path'],before=before,after=value))
                record['values'][identity]=dict(value)
    output=dict(format='ntbox-registry-snapshot',version=1,view=view,keys=[
        dict(path=keys[k]['path'],values=[keys[k]['values'][v] for v in sorted(keys[k]['values'])]) for k in sorted(keys)])
    return output,dict(view=view,physical_hives_preserved=True,HKCR_merge_performed=False,
                       deletion_policy='retain-base-except-superseded-legacy-COM-aliases' if prefer_captured_classes else 'preserve-base-resources',overrides=overrides,
                       retired_legacy_COM_aliases=retired,prefer_captured_classes=prefer_captured_classes)
