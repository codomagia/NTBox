"""Developer checkpoint adapter for native core; not a runtime or IPC service."""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import tempfile

P, U, W = C.c_void_p, C.c_uint, C.c_wchar_p
VISITOR = C.CFUNCTYPE(U, P, W, U, W, U, P, U)


def api(path):
    dll=C.CDLL(str(path))
    signatures={'new':(P,[]), 'free':(None,[P]), 'seal':(None,[P]),
                'seed_key':(U,[P,W,U,C.POINTER(P)]),
                'seed_value':(U,[P,P,W,U,P,U]), 'visit':(U,[P,VISITOR,P])}
    for name,(result,args) in signatures.items():
        fn=getattr(dll,'nb_'+name); fn.restype=result; fn.argtypes=args
    return dll


def capture(dll, db):
    records=[]; errors=[]
    def receive(context,path,view,name,kind,data,size):
        try:
            if name is None:
                records.append({'path':path,'view':view,'values':[]})
            else:
                records[-1]['values'].append({'name':name,'type':kind,
                    'data_hex':C.string_at(data,size).hex() if size else ''})
            return 0
        except Exception as exc:
            errors.append(exc); return 8
    callback=VISITOR(receive)
    status=dll.nb_visit(db,callback,None)
    if errors: raise errors[0]
    if status: raise ValueError(f'Native snapshot failed: {status}')
    for key in records: key['values'].sort(key=lambda v:v['name'])
    records.sort(key=lambda k:(k['view'],k['path']))
    return records


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')


def save(path, records, profile_hash):
    if len(profile_hash)!=64 or any(c not in '0123456789abcdef' for c in profile_hash):
        raise ValueError('Expected SHA-256 profile identity')
    payload={'format':'ntbox-visible-checkpoint','version':1,'profile_sha256':profile_hash,'keys':records}
    envelope={'sha256':hashlib.sha256(canonical(payload)).hexdigest(),'payload':payload}
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(canonical(envelope)); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def restore(dll,path,profile_hash):
    envelope=json.loads(Path(path).read_text(encoding='utf-8'))
    payload=envelope['payload']
    if hashlib.sha256(canonical(payload)).hexdigest()!=envelope['sha256']:
        raise ValueError('Checkpoint checksum mismatch')
    if payload['format']!='ntbox-visible-checkpoint' or payload['version']!=1 or payload['profile_sha256']!=profile_hash:
        raise ValueError('Checkpoint format or profile mismatch')
    # Rebuild into a new database. Never overlay a checkpoint onto the old base:
    # that would resurrect deleted values/keys.
    db=dll.nb_new()
    if not db: raise MemoryError()
    try:
        for record in payload['keys']:
            key=P()
            status=dll.nb_seed_key(db,record['path'],record['view'],C.byref(key))
            if status: raise ValueError(f'Invalid checkpoint key: {status}')
            for value in record['values']:
                raw=bytes.fromhex(value['data_hex']); buf=C.create_string_buffer(raw)
                status=dll.nb_seed_value(db,key,value['name'],value['type'],buf,len(raw))
                if status: raise ValueError(f'Invalid checkpoint value: {status}')
        dll.nb_seal(db)
        return db
    except BaseException:
        dll.nb_free(db)
        raise
