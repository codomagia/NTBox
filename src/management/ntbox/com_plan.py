"""Local in-process COM plans; Windows handles activation and apartments."""
import struct
import uuid
from xml.sax.saxutils import quoteattr
from ntbox.bundle import local
from ntbox.file_plan import wide


def managed_pe(server,arch,allow_mixed=False):
    """Check CLR headers and bitness. Mixed dependencies require the exact host machine."""
    data=server.read_bytes()
    try:
        if data[:2]!=b'MZ': raise ValueError()
        offset=struct.unpack_from('<I',data,60)[0]
        if data[offset:offset+4]!=b'PE\0\0': raise ValueError()
        machine,sections=struct.unpack_from('<HH',data,offset+4)
        size,flags=struct.unpack_from('<HH',data,offset+20)
        if not flags&0x2000: raise ValueError()
        optional=offset+24; magic=struct.unpack_from('<H',data,optional)[0]
        directory=optional+(96 if magic==0x10b else 112 if magic==0x20b else 0)
        if directory==optional or size<directory-optional+15*8: raise ValueError()
        rva,length=struct.unpack_from('<II',data,directory+14*8)
        if not rva or length<24: raise ValueError()
        cli=None
        for i in range(sections):
            section=optional+size+i*40
            _,virtual,raw_size,raw=struct.unpack_from('<IIII',data,section+8)
            if virtual<=rva and rva-virtual+24<=raw_size:
                cli=raw+rva-virtual; break
        if cli is None: raise ValueError()
        corflags=struct.unpack_from('<I',data,cli+16)[0]
        pure=bool(corflags&1) and not corflags&0x10
        if not pure and (not allow_mixed or machine!=(0x14c if arch=='x86' else 0x8664)): raise ValueError()
        if machine not in (0x14c,0x8664) or (arch=='x86' and machine!=0x14c) or (arch=='x64' and corflags&2):
            raise ValueError()
    except (ValueError,struct.error):
        raise ValueError('Managed server must be a compatible pure-IL PE DLL') from None


def compile_com(bundle,arch,entries=None):
    if entries is None:
        from ntbox.com_registry import resolve
        entries,_=resolve(bundle,arch)
    if len(entries)>1024: raise ValueError('COM plan exceeds 1024 classes')
    records=[]; manifests={}
    extended=any('managed' in entry for entry in entries)
    for entry in entries:
        clsid=uuid.UUID(entry['clsid'])
        server=local(bundle['root'],entry['server'])
        if not server.is_relative_to(bundle['paths']['payload']):
            raise ValueError('COM server must be inside payload')
        managed=entry.get('managed')
        with server.open('rb') as stream:
            dos=stream.read(64)
            if len(dos)!=64 or dos[:2]!=b'MZ': raise ValueError('COM server must be a PE DLL')
            stream.seek(struct.unpack_from('<I',dos,60)[0]); pe=stream.read(24)
        expected=0x14c if arch=='x86' else 0x8664
        if len(pe)!=24 or pe[:4]!=b'PE\0\0' or (not managed and struct.unpack_from('<H',pe,4)[0]!=expected) or not struct.unpack_from('<H',pe,22)[0]&0x2000:
            raise ValueError('COM server architecture or DLL flag mismatch')
        # The root assembly directory is the manifest's directory. lpAssemblyDirectory
        # only controls private dependency probing; it cannot relocate root files.
        name=(server.parent/f'ntbox-com-{clsid.hex}.manifest').relative_to(bundle['root']).as_posix()
        architecture='x86' if arch=='x86' else 'amd64'
        xml=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\n'
             f'  <assemblyIdentity type="win32" name="NTBox.Com.{clsid.hex}" version="1.0.0.0" processorArchitecture="{architecture}"/>\n'
             f'  <file name={quoteattr(server.name)}><comClass clsid="{{{str(clsid).upper()}}}" threadingModel="{entry["threading_model"]}"/></file>\n'
             '</assembly>\n')
        manifests[name]=xml.encode('utf-8')
        runtime=''
        if managed:
            managed_pe(server,arch)
            token=managed.get('public_key_token')
            identity=f'name={quoteattr(managed["assembly_name"])} version="{managed["assembly_version"]}"'
            if token: identity+=' publicKeyToken="'+token.lower()+'"'
            # Omit processorArchitecture: old CLR assemblies can have None, not MSIL.
            xml=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                 '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">\n'
                 f'  <assemblyIdentity {identity}/>\n'
                 f'  <clrClass clsid="{{{str(clsid).upper()}}}" name={quoteattr(managed["class_name"])} threadingModel="{entry["threading_model"]}" runtimeVersion="{managed["runtime_version"]}"/>\n'
                 f'  <file name={quoteattr(server.name)}/>\n</assembly>\n')
            manifests[name]=xml.encode('utf-8')
            expected_identity=f'{managed["assembly_name"]}, Version={managed["assembly_version"]}, Culture=neutral, PublicKeyToken={token.lower() if token else "null"}'
            assemblies=[server]+[local(bundle['root'],p) for p in managed.get('dependencies',[])]
            relative=[]
            for path in assemblies:
                if not path.is_relative_to(bundle['paths']['payload']): raise ValueError('Managed assembly must be inside payload')
                managed_pe(path,arch,allow_mixed=path!=server)
                value=path.relative_to(bundle['root']).as_posix()
                if any(c in value for c in '\r\n\0'): raise ValueError('Invalid managed assembly path')
                relative.append(value)
            manifests[name+'.assemblies']=(expected_identity+'\n'+'\n'.join(relative)+'\n').encode('utf-8')
            runtime='v4.0.30319' if managed['runtime_version']=='v4.0.30319' else 'v2.0.50727'
        record=clsid.bytes_le+wide(server.relative_to(bundle['root']).as_posix())+wide(name)
        if extended: record=struct.pack('<I',1 if managed else 0)+runtime.encode('utf-16-le').ljust(64,b'\0')+record
        records.append(record)
    return struct.pack('<4sI',b'NBC2' if extended else b'NBC1',len(records))+b''.join(records),manifests
