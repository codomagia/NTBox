"""Compile explicit filesystem redirects without embedding the bundle location."""
import ntpath
import struct
import re


def redirect_source(value):
    if not isinstance(value,str): raise ValueError('File redirect source must be a string')
    source=ntpath.normpath(value).replace('/','\\')
    if source.startswith(('\\\\?\\','\\\\.\\')) or any(c in source for c in '*?\0'):
        raise ValueError('File redirect source must use an ordinary absolute Windows path')
    if '%' in source:
        if not re.fullmatch(r'%(?:[A-Za-z_][A-Za-z0-9_]*|ProgramFiles\(x86\))%\\[^%:]+',source,re.I):
            raise ValueError('Expected one leading environment variable and a relative suffix')
    elif not ntpath.isabs(source) or not ntpath.splitdrive(source)[0]:
        raise ValueError('Absolute file redirect source required')
    return source


def wide(text):
    raw=text.encode('utf-16-le')
    if '\0' in text or len(raw)>=2048:
        raise ValueError('File redirect exceeds native capacity')
    return raw+b'\0'*(2048-len(raw))


def compile_redirects(bundle):
    from ntbox.bundle import local
    rules=bundle['config'].get('redirects',[])
    if len(rules)>32:
        raise ValueError('At most 32 file redirects supported')
    records=[]
    for rule in rules:
        source=redirect_source(rule['source'])
        target=local(bundle['root'],rule['target']).relative_to(bundle['root']).as_posix()
        records.append((source,target))
    records.sort(key=lambda r:len(r[0]),reverse=True)
    return struct.pack('<4sI',b'NBF1',len(records))+b''.join(wide(s)+wide(t) for s,t in records)


def compile_trace(bundle,registry=False):
    options=bundle['config'].get('diagnostics',{})
    kind='registry' if registry else 'file'
    mode=2 if bundle['config'].get('application',{}).get('mode')=='capture' else {'off':0,'failures':1,'all':2}[options.get(kind+'_trace','off')]
    limit=options.get(kind+'_trace_max_bytes',16*1024*1024)
    logs=bundle['paths']['logs'].relative_to(bundle['root']).as_posix()
    return struct.pack('<4sIII',b'NBR1' if registry else b'NBT1',mode,limit,0)+wide(logs)
