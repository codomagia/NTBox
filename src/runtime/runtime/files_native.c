#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include <string.h>
#include <wchar.h>
#include "file_bridge.h"
#include "nt_types.h"
#include "file_trace.h"

typedef struct { nb_attributes attributes; nb_unicode name; wchar_t *buffer; } native_path;
static FARPROC original(const char *name);
static nb_status status(unsigned error) {
    switch(error) {
    case ERROR_NOT_ENOUGH_MEMORY: return NB_STATUS(0xc0000017);
    case ERROR_FILENAME_EXCED_RANGE: return NB_STATUS(0xc0000106);
    case ERROR_PATH_NOT_FOUND: return NB_STATUS(0xc000003a);
    default: return NB_INVALID_PARAMETER;
    }
}

/* 0 delegates the untouched OBJECT_ATTRIBUTES, 1 supplies a mapped copy.
 * Never reinterpret a device path as a Win32 relative filename. */
static int prepare(nb_attributes *attr,native_path *out,nb_status *failure) {
    if(nb_capture) return 0;
    if(!attr || attr->Length!=sizeof(*attr) || !attr->ObjectName) return 0;
    nb_unicode *name=attr->ObjectName;
    if(name->Length%2 || name->Length>name->MaximumLength || (name->Length && !name->Buffer)) return 0;
    if(!name->Length) return 0;
    size_t length=name->Length/2;
    wchar_t *text=HeapAlloc(GetProcessHeap(),0,(length+1)*sizeof(wchar_t));
    if(!text) { *failure=status(ERROR_NOT_ENOUGH_MEMORY); return -1; }
    memcpy(text,name->Buffer,name->Length); text[length]=0;
    if(wcslen(text)!=length) { HeapFree(GetProcessHeap(),0,text); *failure=NB_STATUS(0xc0000033); return -1; }
    wchar_t *candidate=NULL; LPCWSTR dos=NULL;
    if(attr->RootDirectory) {
        if(text[0]=='\\') { HeapFree(GetProcessHeap(),0,text); return 0; }
        candidate=HeapAlloc(GetProcessHeap(),0,65536);
        if(!candidate) { HeapFree(GetProcessHeap(),0,text); *failure=status(ERROR_NOT_ENOUGH_MEMORY); return -1; }
        DWORD n=GetFinalPathNameByHandleW(attr->RootDirectory,candidate,32768,FILE_NAME_NORMALIZED|VOLUME_NAME_DOS);
        if(!n || n>=32768) { HeapFree(GetProcessHeap(),0,candidate); HeapFree(GetProcessHeap(),0,text); return 0; }
        if(n+1+length>=32768) {
            HeapFree(GetProcessHeap(),0,candidate); HeapFree(GetProcessHeap(),0,text);
            *failure=status(ERROR_FILENAME_EXCED_RANGE); return -1;
        }
        wcscat(candidate,L"\\"); wcscat(candidate,text); dos=candidate;
    } else if(!_wcsnicmp(text,L"\\??\\",4)) {
        dos=text+4;
    } else if(!_wcsnicmp(text,L"\\DosDevices\\",12)) {
        dos=text+12;
    } else { HeapFree(GetProcessHeap(),0,text); return 0; }
    wchar_t *unc=NULL;
    if(!_wcsnicmp(dos,L"UNC\\",4)) {
        size_t n=wcslen(dos+4);
        unc=HeapAlloc(GetProcessHeap(),0,(n+3)*sizeof(wchar_t));
        if(unc) { unc[0]=unc[1]='\\'; wcscpy(unc+2,dos+4); dos=unc; }
        else {
            if(candidate) HeapFree(GetProcessHeap(),0,candidate);
            HeapFree(GetProcessHeap(),0,text); *failure=status(ERROR_NOT_ENOUGH_MEMORY); return -1;
        }
    }
    /* A relative DOS name in a native absolute namespace has different meaning. */
    int absolute=(wcslen(dos)>=3 && dos[1]==':' && dos[2]=='\\') || !wcsncmp(dos,L"\\\\",2);
    wchar_t *mapped=NULL; unsigned error=absolute?nb_file_translate(dos,&mapped):0;
    if(unc) HeapFree(GetProcessHeap(),0,unc);
    if(candidate) HeapFree(GetProcessHeap(),0,candidate);
    HeapFree(GetProcessHeap(),0,text);
    if(error) { *failure=status(error); return -1; }
    if(!mapped) return 0;
    int network=mapped[0]=='\\' && mapped[1]=='\\';
    size_t n=wcslen(mapped)+(network?6:4);
    if(n>32766) { HeapFree(GetProcessHeap(),0,mapped); *failure=status(ERROR_FILENAME_EXCED_RANGE); return -1; }
    out->buffer=HeapAlloc(GetProcessHeap(),0,(n+1)*sizeof(wchar_t));
    if(!out->buffer) { HeapFree(GetProcessHeap(),0,mapped); *failure=status(ERROR_NOT_ENOUGH_MEMORY); return -1; }
    wcscpy(out->buffer,network?L"\\??\\UNC\\":L"\\??\\"); wcscat(out->buffer,mapped+(network?2:0));
    HeapFree(GetProcessHeap(),0,mapped);
    out->name.Length=(USHORT)(n*2); out->name.MaximumLength=(USHORT)((n+1)*2); out->name.Buffer=out->buffer;
    out->attributes=*attr; out->attributes.RootDirectory=NULL; out->attributes.ObjectName=&out->name;
    return 1;
}

static nb_status NTAPI hook_NtCreateFile(PHANDLE handle,ACCESS_MASK access,nb_attributes *attr,nb_io_status *io,
    PLARGE_INTEGER allocation,ULONG attributes,ULONG share,ULONG disposition,ULONG options,PVOID ea,ULONG ea_length) {
    DWORD saved=GetLastError(); native_path path={0}; nb_status st=0; int mapped=prepare(attr,&path,&st);
    nb_file_event *event=nb_file_trace_begin_nt("NtCreateFile",attr,path.buffer);
    SetLastError(saved);
    if(mapped>=0) st=((nb_nt_create_file_fn)original("NtCreateFile"))(handle,access,mapped?&path.attributes:attr,
        io,allocation,attributes,share,disposition,options,ea,ea_length);
    saved=GetLastError(); nb_file_trace_end(event,st>=0,(DWORD)st,saved,1,mapped<0);
    if(path.buffer) HeapFree(GetProcessHeap(),0,path.buffer); SetLastError(saved); return st;
}
static nb_status NTAPI hook_NtOpenFile(PHANDLE handle,ACCESS_MASK access,nb_attributes *attr,nb_io_status *io,ULONG share,ULONG options) {
    DWORD saved=GetLastError(); native_path path={0}; nb_status st=0; int mapped=prepare(attr,&path,&st);
    nb_file_event *event=nb_file_trace_begin_nt("NtOpenFile",attr,path.buffer);
    SetLastError(saved);
    if(mapped>=0) st=((nb_nt_open_file_fn)original("NtOpenFile"))(handle,access,mapped?&path.attributes:attr,io,share,options);
    saved=GetLastError(); nb_file_trace_end(event,st>=0,(DWORD)st,saved,1,mapped<0);
    if(path.buffer) HeapFree(GetProcessHeap(),0,path.buffer); SetLastError(saved); return st;
}
#define QUERY(name) \
static nb_status NTAPI hook_##name(nb_attributes *attr,PVOID data) { \
    DWORD saved=GetLastError(); native_path path={0}; nb_status st=0; int mapped=prepare(attr,&path,&st); \
    nb_file_event *event=nb_file_trace_begin_nt(#name,attr,path.buffer); \
    SetLastError(saved); if(mapped>=0) st=((nb_nt_file_attr_fn)original(#name))(mapped?&path.attributes:attr,data); \
    saved=GetLastError(); nb_file_trace_end(event,st>=0,(DWORD)st,saved,1,mapped<0); \
    if(path.buffer) HeapFree(GetProcessHeap(),0,path.buffer); SetLastError(saved); return st; }
QUERY(NtQueryAttributesFile)
QUERY(NtQueryFullAttributesFile)
static nb_status NTAPI hook_NtDeleteFile(nb_attributes *attr) {
    DWORD saved=GetLastError(); native_path path={0}; nb_status st=0; int mapped=prepare(attr,&path,&st);
    nb_file_event *event=nb_file_trace_begin_nt("NtDeleteFile",attr,path.buffer);
    SetLastError(saved); if(mapped>=0) st=((nb_nt_delete_file_fn)original("NtDeleteFile"))(mapped?&path.attributes:attr);
    saved=GetLastError(); nb_file_trace_end(event,st>=0,(DWORD)st,saved,1,mapped<0);
    if(path.buffer) HeapFree(GetProcessHeap(),0,path.buffer); SetLastError(saved); return st;
}
static nb_status NTAPI hook_NtSetInformationFile(HANDLE file,nb_io_status *io,PVOID information,ULONG length,
                                                ULONG info_class) {
    nb_nt_set_file_info_fn call=(nb_nt_set_file_info_fn)original("NtSetInformationFile");
    if(nb_capture || (info_class!=NB_FILE_RENAME_INFORMATION && info_class!=NB_FILE_RENAME_INFORMATION_EX))
        return call(file,io,information,length,info_class);

    const size_t header=offsetof(nb_file_rename,FileName);
    nb_file_rename *input=information;
    if(!input || length<header || !input->FileNameLength || input->FileNameLength>length-header ||
       input->FileNameLength>65534 || input->FileNameLength%sizeof(wchar_t))
        return call(file,io,information,length,info_class);

    DWORD saved=GetLastError();
    USHORT bytes=(USHORT)input->FileNameLength;
    nb_unicode name={bytes,bytes,input->FileName};
    nb_attributes destination={sizeof(destination),input->RootDirectory,&name,0,NULL,NULL};
    native_path path={0};
    nb_status st=NB_SUCCESS;
    int mapped=prepare(&destination,&path,&st);
    nb_file_rename *replacement=NULL;
    if(mapped>0) {
        size_t used=header+path.name.Length;
        length=(ULONG)(used<sizeof(*replacement)?sizeof(*replacement):used);
        replacement=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,length);
        if(replacement) {
            /* The first field is a Boolean for Rename and flags for RenameEx. */
            memcpy(replacement,input,header);
            replacement->RootDirectory=NULL;
            replacement->FileNameLength=path.name.Length;
            memcpy(replacement->FileName,path.name.Buffer,path.name.Length);
            information=replacement;
        } else {
            mapped=-1;
            st=status(ERROR_NOT_ENOUGH_MEMORY);
        }
    }

    nb_file_event *event=nb_file_trace_begin_nt("NtSetInformationFile",&destination,path.buffer);
    SetLastError(saved);
    if(mapped>=0) st=call(file,io,information,length,info_class);
    saved=GetLastError();
    nb_file_trace_end(event,st>=0,(DWORD)st,saved,1,mapped<0);
    if(replacement) HeapFree(GetProcessHeap(),0,replacement);
    if(path.buffer) HeapFree(GetProcessHeap(),0,path.buffer);
    SetLastError(saved);
    return st;
}
#define B(name) {#name,L"ntdll.dll",hook_##name,NULL}
static nb_binding bindings[]={B(NtCreateFile),B(NtOpenFile),B(NtQueryAttributesFile),
    B(NtQueryFullAttributesFile),B(NtDeleteFile),B(NtSetInformationFile)};
nb_binding *nb_native_file_bindings(unsigned *count) { *count=sizeof(bindings)/sizeof(*bindings); return bindings; }
static FARPROC original(const char *name) {
    for(unsigned i=0;i<sizeof(bindings)/sizeof(*bindings);i++) if(!strcmp(name,bindings[i].name)) return nb_registry_trampoline(bindings[i].original);
    return NULL;
}
