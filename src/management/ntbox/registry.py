"""Lossless registry values, explicit errors, no host registry access."""
import re
import struct


def unquote(text):
    if not (text.startswith('"') and text.endswith('"')):
        raise ValueError('Expected quoted string')
    text = text[1:-1]
    out = []
    i = 0
    while i < len(text):
        if text[i] == '\\':
            i += 1
            if i == len(text) or text[i] not in ('\\', '"'):
                raise ValueError('Unsupported string escape')
        elif text[i] == '"':
            raise ValueError('Unescaped quote')
        out.append(text[i])
        i += 1
    return ''.join(out)


def decode_reg(data):
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16')
    return data.decode('utf-8-sig')


def parse_reg(text):
    """Snapshot importer. Reject deletion scripts and ambiguous duplicate values."""
    keys = {}
    current = None
    pending = ''
    for number, raw in enumerate(text.splitlines(), 1):
        line = pending + raw.strip()
        if line.endswith('\\'):
            pending = line[:-1]
            continue
        pending = ''
        if not line or line.startswith(';') or line in (
            'Windows Registry Editor Version 5.00', 'REGEDIT4'
        ):
            continue
        try:
            if line.startswith('[') and line.endswith(']'):
                path = line[1:-1]
                if path.split('\\')[0] not in (
                    'HKEY_LOCAL_MACHINE', 'HKEY_CURRENT_USER', 'HKEY_CLASSES_ROOT',
                    'HKEY_USERS', 'HKEY_CURRENT_CONFIG'
                ):
                    raise ValueError('Unsupported hive or deletion directive')
                current = keys.setdefault(path.casefold(), {'path': path, 'values': {}})
                continue
            match = re.fullmatch(r'(@|"(?:[^"\\]|\\.)*")\s*=(.*)', line)
            if current is None or not match:
                raise ValueError('Invalid registry statement')
            name = '' if match[1] == '@' else unquote(match[1])
            encoded = match[2].strip()
            if encoded.startswith('"'):
                kind, data = 1, (unquote(encoded) + '\0').encode('utf-16-le')
            elif re.fullmatch(r'dword:[0-9a-fA-F]{1,8}', encoded):
                kind, data = 4, struct.pack('<I', int(encoded[6:], 16))
            else:
                hex_match = re.fullmatch(r'hex(?:\(([0-9a-fA-F]+)\))?:(.*)', encoded)
                if not hex_match:
                    raise ValueError('Unsupported value syntax or deletion')
                kind = int(hex_match[1], 16) if hex_match[1] else 3
                payload = hex_match[2].strip()
                if payload and not re.fullmatch(r'[0-9a-fA-F]{2}(?:\s*,\s*[0-9a-fA-F]{2})*', payload):
                    raise ValueError('Invalid hex byte list')
                data = bytes.fromhex(payload.replace(',', ' '))
            value = {'name': name, 'type': kind, 'data_hex': data.hex()}
            previous = current['values'].get(name.casefold())
            if previous and (previous['type'], previous['data_hex']) != (kind, data.hex()):
                raise ValueError('Conflicting duplicate value')
            current['values'][name.casefold()] = value
        except ValueError as exc:
            raise ValueError(f'Line {number}: {exc}') from exc
    if pending:
        raise ValueError('Unfinished continuation')
    if not keys:
        raise ValueError('No registry keys')
    return {'format': 'ntbox-registry-snapshot', 'version': 1, 'keys': [
        {'path': keys[k]['path'], 'values': [keys[k]['values'][v] for v in sorted(keys[k]['values'])]}
        for k in sorted(keys)
    ]}
