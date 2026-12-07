"""Three-way rebase of current NBS1 snapshots, preserving COW changes/deletions."""
import struct
import zlib

LIMIT = 128 * 1024 * 1024


def decode(raw):
    if len(raw) < 48 or len(raw) > LIMIT + 48 or raw[:4] != b'NBS1':
        raise ValueError('Invalid NBS1 snapshot')
    size, crc, reserved = struct.unpack_from('<3I', raw, 36)
    if reserved or size != len(raw) - 48 or zlib.crc32(raw[48:]) != crc:
        raise ValueError('NBS1 length/CRC mismatch')
    keys = {}; values = {}; pos = 48
    def text(data):
        if len(data) < 2 or data[-2:] != b'\0\0':
            raise ValueError('Invalid NBS1 string')
        value = data[:-2].decode('utf-16-le')
        if '\0' in value:
            raise ValueError('Embedded NUL in NBS1 string')
        return value
    while pos < len(raw):
        if pos + 24 > len(raw):
            raise ValueError('Truncated NBS1 record')
        kind, view, kp, nv, typ, length = struct.unpack_from('<6I', raw, pos); pos += 24
        if kind not in (0, 1, 2) or view not in (32, 64) or not 0 < kp <= 32768 or nv > 32768 or pos + 2*(kp+nv)+length > len(raw):
            raise ValueError('Invalid NBS1 record')
        path = text(raw[pos:pos+kp*2]); pos += kp*2
        name = text(raw[pos:pos+nv*2]) if nv else None; pos += nv*2
        data = raw[pos:pos+length]; pos += length
        key = (view, path.casefold())
        if not kind:
            if nv or typ or length or key in keys:
                raise ValueError('Invalid/duplicate NBS1 key')
            keys[key] = path
        else:
            if name is None or (key, name.casefold()) in values:
                raise ValueError('Invalid/duplicate NBS1 value')
            if kind==2:
                if typ not in (1,2) or len(data)<12:raise ValueError('Invalid NBS1 binding')
                lengths=struct.unpack_from('<3I',data)
                if 12+2*sum(lengths)!=len(data):raise ValueError('Invalid NBS1 binding lengths')
                offset=12
                for n in lengths:text(data[offset:offset+n*2]);offset+=n*2
            values[(key, name.casefold())] = (path, name, kind, typ, data)
    if any(key not in keys for key, name in values):
        raise ValueError('NBS1 value without key')
    return raw[4:36], keys, values


def encode(profile, keys, values):
    payload = bytearray()
    grouped={}
    for (owner,name),record in values.items():grouped.setdefault(owner,[]).append((name,record))
    def wide(text):return (text+'\0').encode('utf-16-le')
    for key, path in sorted(keys.items()):
        p = wide(path); payload.extend(struct.pack('<6I', 0, key[0], len(p)//2, 0, 0, 0)); payload.extend(p)
        for name,(original,spelling,kind,typ,data) in sorted(grouped.get(key,[])):
            n = wide(spelling)
            payload.extend(struct.pack('<6I', kind, key[0], len(p)//2, len(n)//2, typ, len(data)))
            payload.extend(p);payload.extend(n);payload.extend(data)
    if len(payload) > LIMIT:raise ValueError('Rebased state too large')
    return b'NBS1'+profile+struct.pack('<3I',len(payload),zlib.crc32(payload),0)+payload


def rebase(old_base, checkpoint, new_base):
    old_id, old_keys, old_values = decode(old_base)
    state_id, state_keys, state_values = decode(checkpoint)
    new_id, keys, values = decode(new_base)
    if old_id != state_id:raise ValueError('Checkpoint belongs to a different runtime profile')
    deleted = set(old_keys) - set(state_keys)
    for key in list(keys):
        if any(key[0] == gone[0] and (key[1] == gone[1] or key[1].startswith(gone[1]+'\\')) for gone in deleted):
            keys.pop(key)
            values = {v:r for v,r in values.items() if v[0] != key}
    for key, path in state_keys.items():
        if key not in old_keys:keys[key] = path
    for identity in set(old_values) - set(state_values):values.pop(identity,None)
    changed = 0
    for identity, record in state_values.items():
        if identity not in old_values or old_values[identity][2:] != record[2:]:
            values[identity] = record;keys[identity[0]] = state_keys[identity[0]];changed += 1
    return encode(new_id,keys,values), dict(user_values=changed,deleted_values=len(set(old_values)-set(state_values)),deleted_keys=len(deleted))
