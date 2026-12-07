#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <sddl.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include "hooks.h"
#include "registry_bridge.h"
#include "nt_types.h"
static wchar_t current_user[256];
int nb_reg_current_user_token(HANDLE token) {
    if(!token) return 0;
    DWORD size=0;LPWSTR sid=NULL;int match=0;
    GetTokenInformation(token,TokenUser,NULL,0,&size);
    TOKEN_USER *user=size?malloc(size):NULL;
    if(user && GetTokenInformation(token,TokenUser,user,size,&size) && ConvertSidToStringSidW(user->User.Sid,&sid))
        match=!wcscmp(current_user+15,sid);
    if(sid) LocalFree(sid);
    free(user);return match;
}
static FARPROC original(const char *name);
static nb_status status(unsigned st) {
    switch(st) {
    case 0: return 0;
    case ERROR_FILE_NOT_FOUND: return NB_MISSING;
    case ERROR_PATH_NOT_FOUND: return NB_STATUS(0xc000003a);
    case ERROR_ACCESS_DENIED: return NB_ACCESS;
    case ERROR_INVALID_HANDLE: return NB_INVALID_HANDLE;
    case ERROR_NOT_ENOUGH_MEMORY: return NB_STATUS(0xc0000017);
    case ERROR_MORE_DATA: return NB_OVERFLOW;
    case ERROR_NO_MORE_ITEMS: return NB_NO_MORE;
    case ERROR_KEY_DELETED: return NB_DELETED;
    case ERROR_KEY_HAS_CHILDREN: return NB_STATUS(0xc0000121);
    case ERROR_NOT_SUPPORTED: return NB_NOT_SUPPORTED;
    case ERROR_TIMEOUT: return NB_STATUS(0xc00000b5);
    case ERROR_INVALID_PARAMETER: case ERROR_FILENAME_EXCED_RANGE: return NB_INVALID_PARAMETER;
    default: return NB_STATUS(0xc0000001);
    }
}
static int text(nb_unicode *value,wchar_t *out,size_t capacity,int optional) {
    if(!value) { out[0]=0; return optional; }
    if(value->Length%2 || value->Length>value->MaximumLength || value->Length/2>=capacity ||
        (value->Length && !value->Buffer)) return 0;
    size_t n=value->Length/2;
    for(size_t i=0;i<n;i++) if(!value->Buffer[i]) return 0;
    if(n) memcpy(out,value->Buffer,n*2);
    out[n]=0; return 1;
}
static int starts(const wchar_t *path,const wchar_t *prefix) {
    size_t n=wcslen(prefix);
    return !_wcsnicmp(path,prefix,n) && (!path[n] || path[n]=='\\');
}
/* Handles returned by unadapted APIs (or DuplicateHandle) need not be in the
 * Win32 tracking table. Ask Windows for their real identity before routing a
 * child operation. Never substitute an arbitrary user's SID with current HKCU. */
int nb_reg_resolve_host(HKEY handle,wchar_t path[512],unsigned *view) {
    DWORD saved=GetLastError();
    nb_nt_query_key_fn query=(nb_nt_query_key_fn)original("NtQueryKey");
    struct { ULONG bytes; wchar_t name[512]; } info;
    ULONG needed=0;int result=0;
    if(!query || !handle || query(handle,3,&info,sizeof(info)-2,&needed)<0 ||
        info.bytes%2 || info.bytes>=sizeof(info.name)) goto done;
    info.name[info.bytes/2]=0;
    const wchar_t *prefix=NULL,*tail=NULL;
    if(starts(info.name,L"\\Registry\\Machine")) {
        prefix=L"HKEY_LOCAL_MACHINE";tail=info.name+17;
    } else if(starts(info.name,current_user)) {
        prefix=L"HKEY_CURRENT_USER";tail=info.name+wcslen(current_user);
    } else {
        wchar_t classes[280];wcscpy(classes,current_user);wcscat(classes,L"_Classes");
        if(starts(info.name,classes)) {prefix=L"HKEY_CURRENT_USER\\Software\\Classes";tail=info.name+wcslen(classes);}
    }
    if(!prefix || wcslen(prefix)+wcslen(tail)>=512) goto done;
    wcscpy(path,prefix);wcscat(path,tail);
    for(const wchar_t *p=path;*p;p++) if(!_wcsnicmp(p,L"\\Wow6432Node",12) && (!p[12] || p[12]=='\\')) {*view=32;break;}
    result=1;
done:
    SetLastError(saved);return result;
}
/* Return 1=virtual, 0=host, negative Win32 error. Never rewrite unknown SID roots. */
static int attributes(nb_attributes *attr,HKEY *root,wchar_t sub[512]) {
    if(!attr || attr->Length!=sizeof(*attr) || !text(attr->ObjectName,sub,512,0)) return -ERROR_INVALID_PARAMETER;
    if(attr->RootDirectory) *root=(HKEY)attr->RootDirectory;
    else {
        const wchar_t *after=NULL;
        if(starts(sub,L"\\Registry\\Machine")) { *root=HKEY_LOCAL_MACHINE; after=sub+17; }
        else if(starts(sub,current_user)) { *root=HKEY_CURRENT_USER; after=sub+wcslen(current_user); }
        else return 0;
        if(*after=='\\') after++;
        memmove(sub,after,(wcslen(after)+1)*2);
    }
    return nb_reg_mapped(*root,sub);
}
static nb_status open_key(PHANDLE out,ACCESS_MASK access,nb_attributes *attr,ULONG options,int create,
    ULONG title,nb_unicode *cls,PULONG disposition,const char *api) {
    HKEY root=NULL; wchar_t sub[512]; int mapped=attributes(attr,&root,sub);
    if(nb_capture) mapped=0;
    if(mapped<0) return status((unsigned)-mapped);
    if(!mapped) {
        nb_status st;
        if(create) st=((nb_nt_create_fn)original(api))(out,access,attr,title,cls,options,disposition);
        else if(!strcmp(api,"NtOpenKeyEx")) st=((nb_nt_open_ex_fn)original(api))(out,access,attr,options);
        else st=((nb_nt_open_fn)original(api))(out,access,attr);
        if(st>=0 && root && out) {
            DWORD error=GetLastError(); unsigned tracked=nb_reg_track(root,sub,(HKEY)*out,access);
            if(nb_capture) SetLastError(error);
            if(tracked) { ((nb_nt_handle_fn)original("NtClose"))(*out); return status(tracked); }
        }
        return st;
    }
    if(!out || title || options || (attr->Attributes&~0x40u)) return NB_INVALID_PARAMETER;
    if(create && (attr->SecurityDescriptor || attr->SecurityQualityOfService || (cls && cls->Length))) return NB_NOT_SUPPORTED;
    DWORD result=0;
    LSTATUS st=create?nb_reg_create(root,sub,access,(PHKEY)out,&result):nb_reg_open(root,sub,0,access,(PHKEY)out);
    if(!st && disposition) *disposition=result;
    return status(st);
}
static nb_status NTAPI nt_open(PHANDLE o,ACCESS_MASK a,nb_attributes *b) { return open_key(o,a,b,0,0,0,NULL,NULL,"NtOpenKey"); }
static nb_status NTAPI nt_open_ex(PHANDLE o,ACCESS_MASK a,nb_attributes *b,ULONG opts) { return open_key(o,a,b,opts,0,0,NULL,NULL,"NtOpenKeyEx"); }
static nb_status NTAPI nt_create(PHANDLE o,ACCESS_MASK a,nb_attributes *b,ULONG t,nb_unicode *c,ULONG opts,PULONG d) {
    return open_key(o,a,b,opts,1,t,c,d,"NtCreateKey");
}
static nb_status NTAPI nt_set(HANDLE h,nb_unicode *n,ULONG title,ULONG type,PVOID data,ULONG size) {
    if(!nb_reg_tagged(h)) return ((nb_nt_set_fn)original("NtSetValueKey"))(h,n,title,type,data,size);
    wchar_t name[128]; if(title || !text(n,name,128,1)) return NB_INVALID_PARAMETER;
    return status(nb_reg_set((HKEY)h,name,type,data,size));
}
static nb_status output(const BYTE *bytes,ULONG fixed,ULONG needed,PVOID dest,ULONG length,PULONG required) {
    if(!required || (length && !dest)) return NB_INVALID_PARAMETER;
    *required=needed;
    if(length<fixed) return NB_TOO_SMALL;
    ULONG copied=length<needed?length:needed;
    if(copied) memcpy(dest,bytes,copied);
    return length<needed?NB_OVERFLOW:NB_SUCCESS;
}
static nb_status value_info(const wchar_t *name,DWORD type,const BYTE *data,DWORD size,ULONG kind,PVOID out,ULONG len,PULONG needed) {
    BYTE bytes[4608]={0}; ULONG header,full,name_bytes=(ULONG)wcslen(name)*2;
    if(kind>4) return NB_INVALID_INFO;
    if((kind==3 || kind==4) && ((uintptr_t)out&7)) return NB_MISALIGNED;
    if(kind==0) { /* KEY_VALUE_BASIC_INFORMATION */
        header=12; full=header+name_bytes;
        memcpy(bytes+4,&type,4); memcpy(bytes+8,&name_bytes,4); memcpy(bytes+12,name,name_bytes);
    } else if(kind==2 || kind==4) { /* Partial / PartialAlign64 */
        header=kind==2?12:8; full=header+size;
        memcpy(bytes+(kind==2?4:0),&type,4); memcpy(bytes+(kind==2?8:4),&size,4);
        if(size) memcpy(bytes+header,data,size);
    } else { /* Full / FullAlign64 */
        /* Windows aligns FullInformation value payloads to 8 bytes, including
         * the ordinary (non-Align64) class on both tested x86/x64 processes. */
        header=20; ULONG alignment=8;
        ULONG offset=(header+name_bytes+alignment-1)&~(alignment-1);
        full=offset+size;
        memcpy(bytes+4,&type,4); memcpy(bytes+8,&offset,4); memcpy(bytes+12,&size,4);
        memcpy(bytes+16,&name_bytes,4); memcpy(bytes+20,name,name_bytes);
        if(size) memcpy(bytes+offset,data,size);
    }
    return output(bytes,header,full,out,len,needed);
}
static nb_status NTAPI nt_query(HANDLE h,nb_unicode *n,ULONG kind,PVOID out,ULONG length,PULONG needed) {
    if(!nb_reg_tagged(h)) return ((nb_nt_query_fn)original("NtQueryValueKey"))(h,n,kind,out,length,needed);
    wchar_t name[128]; if(!text(n,name,128,1)) return NB_INVALID_PARAMETER;
    if(kind>4) return NB_INVALID_INFO;
    BYTE data[4096]; DWORD type=0,size=sizeof(data);
    unsigned st=nb_reg_query((HKEY)h,name,&type,data,&size); if(st) return status(st);
    if(kind==0 || kind==1 || kind==3) {
        /* These classes return the stored spelling, not the query's casing. */
        for(DWORD index=0;;index++) {
            wchar_t candidate[128]; DWORD chars=128;
            st=nb_reg_enum_value((HKEY)h,index,candidate,&chars,NULL,NULL,NULL);
            if(st) return st==ERROR_NO_MORE_ITEMS?NB_MISSING:status(st);
            if(CompareStringOrdinal(candidate,-1,name,-1,TRUE)==CSTR_EQUAL) { wcscpy(name,candidate); break; }
        }
    }
    return value_info(name,type,data,size,kind,out,length,needed);
}
static nb_status NTAPI nt_enum_value(HANDLE h,ULONG index,ULONG kind,PVOID out,ULONG length,PULONG needed) {
    if(!nb_reg_tagged(h)) return ((nb_nt_enum_fn)original("NtEnumerateValueKey"))(h,index,kind,out,length,needed);
    if(kind>4) return NB_INVALID_INFO;
    wchar_t name[128]; DWORD chars=128,type,size=4096; BYTE data[4096];
    unsigned st=nb_reg_enum_value((HKEY)h,index,name,&chars,&type,data,&size); if(st) return status(st);
    return value_info(name,type,data,size,kind,out,length,needed);
}
static nb_status key_info(const wchar_t *name,ULONG kind,PVOID out,ULONG length,PULONG needed) {
    BYTE bytes[1100]={0}; ULONG count=(ULONG)wcslen(name)*2,header;
    if(kind==0) { header=16; memcpy(bytes+12,&count,4); }
    else if(kind==1) { header=24; memcpy(bytes+20,&count,4); }
    else if(kind==3) { header=4; memcpy(bytes,&count,4); }
    else return NB_INVALID_INFO;
    memcpy(bytes+header,name,count);
    return output(bytes,header,header+count,out,length,needed);
}
static nb_status NTAPI nt_enum_key(HANDLE h,ULONG index,ULONG kind,PVOID out,ULONG length,PULONG needed) {
    if(!nb_reg_tagged(h)) return ((nb_nt_enum_fn)original("NtEnumerateKey"))(h,index,kind,out,length,needed);
    if(kind!=0 && kind!=1) return NB_INVALID_INFO;
    wchar_t name[128]; DWORD chars=128;
    unsigned st=nb_reg_enum_key((HKEY)h,index,name,&chars); if(st) return status(st);
    return key_info(name,kind,out,length,needed);
}
static nb_status NTAPI nt_query_key(HANDLE h,ULONG kind,PVOID out,ULONG length,PULONG needed) {
    if(!nb_reg_tagged(h)) return ((nb_nt_query_key_fn)original("NtQueryKey"))(h,kind,out,length,needed);
    if(kind!=0 && kind!=1 && kind!=3) return NB_INVALID_INFO;
    wchar_t path[512]; unsigned st=nb_reg_path((HKEY)h,path); if(st) return status(st);
    if(kind!=3) { const wchar_t *name=wcsrchr(path,L'\\'); return key_info(name?name+1:path,kind,out,length,needed); }
    wchar_t native[512]; const wchar_t *suffix;
    if(starts(path,L"HKEY_CURRENT_USER")) {
        suffix=path+17; if(wcslen(current_user)+wcslen(suffix)>=512) return NB_INVALID_PARAMETER;
        wcscpy(native,current_user); wcscat(native,suffix);
    } else if(starts(path,L"HKEY_LOCAL_MACHINE")) {
        suffix=path+18; if(wcslen(suffix)+18>=512) return NB_INVALID_PARAMETER;
        wcscpy(native,L"\\Registry\\Machine"); wcscat(native,suffix);
    } else return NB_NOT_SUPPORTED; /* HKCR merged view is a separate resolver. */
    return key_info(native,kind,out,length,needed);
}
static nb_status NTAPI nt_delete_value(HANDLE h,nb_unicode *n) {
    if(!nb_reg_tagged(h)) return ((nb_nt_delete_value_fn)original("NtDeleteValueKey"))(h,n);
    wchar_t name[128]; if(!text(n,name,128,1)) return NB_INVALID_PARAMETER;
    return status(nb_reg_delete_value((HKEY)h,name));
}
static nb_status NTAPI nt_delete_key(HANDLE h) {
    if(!nb_reg_tagged(h)) return ((nb_nt_handle_fn)original("NtDeleteKey"))(h);
    return status(nb_reg_delete_handle((HKEY)h));
}
static nb_status NTAPI nt_close(HANDLE h) {
    if(nb_reg_tagged(h)) return status(nb_reg_close((HKEY)h));
    nb_status st=((nb_nt_handle_fn)original("NtClose"))(h);
    if(st>=0) nb_reg_forget((HKEY)h);
    return st;
}

static nb_file_event *trace_attributes(const char *api,nb_attributes *attr,ACCESS_MASK access) {
    if(!nb_registry_trace_enabled()) return NULL;
    HKEY h=NULL; wchar_t sub[512]={0}; (void)attributes(attr,&h,sub);
    nb_file_event *event=nb_reg_trace_begin(api,h,h?sub:NULL,NULL,access);
    nb_registry_trace_raw(event,attr && attr->Length==sizeof(*attr)?attr->ObjectName:NULL);
    return event;
}
static nb_file_event *trace_value(const char *api,HANDLE h,nb_unicode *value) {
    if(!nb_registry_trace_enabled()) return NULL;
    wchar_t name[32768]; int valid=text(value,name,32768,1);
    return nb_reg_trace_begin(api,(HKEY)h,NULL,valid?name:NULL,0);
}
#define END_NT(expr) SetLastError(saved); nb_status result=(expr); saved=GetLastError(); \
    nb_file_trace_end(event,result>=0,(DWORD)result,saved,1,0); SetLastError(saved); return result
static nb_status NTAPI trace_open(PHANDLE out,ACCESS_MASK access,nb_attributes *attr) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_attributes("NtOpenKey",attr,access);
    END_NT(nt_open(out,access,attr));
}
static nb_status NTAPI trace_open_ex(PHANDLE out,ACCESS_MASK access,nb_attributes *attr,ULONG options) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_attributes("NtOpenKeyEx",attr,access);
    END_NT(nt_open_ex(out,access,attr,options));
}
static nb_status NTAPI trace_create(PHANDLE out,ACCESS_MASK access,nb_attributes *attr,ULONG title,nb_unicode *cls,ULONG options,PULONG disp) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_attributes("NtCreateKey",attr,access);
    END_NT(nt_create(out,access,attr,title,cls,options,disp));
}
static nb_status NTAPI trace_set(HANDLE h,nb_unicode *name,ULONG title,ULONG type,PVOID data,ULONG size) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_value("NtSetValueKey",h,name);
    nb_registry_trace_number(event,"type",type); nb_registry_trace_number(event,"bytes",size);
    END_NT(nt_set(h,name,title,type,data,size));
}
static nb_status NTAPI trace_query(HANDLE h,nb_unicode *name,ULONG kind,PVOID out,ULONG length,PULONG required) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_value("NtQueryValueKey",h,name);
    nb_registry_trace_number(event,"information_class",kind);
    END_NT(nt_query(h,name,kind,out,length,required));
}
static nb_status NTAPI trace_enum_key(HANDLE h,ULONG index,ULONG kind,PVOID out,ULONG length,PULONG required) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_reg_trace_begin("NtEnumerateKey",(HKEY)h,NULL,NULL,0);
    nb_registry_trace_number(event,"information_class",kind); nb_registry_trace_number(event,"index",index);
    END_NT(nt_enum_key(h,index,kind,out,length,required));
}
static nb_status NTAPI trace_enum_value(HANDLE h,ULONG index,ULONG kind,PVOID out,ULONG length,PULONG required) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_reg_trace_begin("NtEnumerateValueKey",(HKEY)h,NULL,NULL,0);
    nb_registry_trace_number(event,"information_class",kind); nb_registry_trace_number(event,"index",index);
    END_NT(nt_enum_value(h,index,kind,out,length,required));
}
static nb_status NTAPI trace_query_key(HANDLE h,ULONG kind,PVOID out,ULONG length,PULONG required) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_reg_trace_begin("NtQueryKey",(HKEY)h,NULL,NULL,0);
    nb_registry_trace_number(event,"information_class",kind);
    END_NT(nt_query_key(h,kind,out,length,required));
}
static nb_status NTAPI trace_delete_value(HANDLE h,nb_unicode *name) {
    DWORD saved=GetLastError(); nb_file_event *event=trace_value("NtDeleteValueKey",h,name);
    END_NT(nt_delete_value(h,name));
}
static nb_status NTAPI trace_delete_key(HANDLE h) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_reg_trace_begin("NtDeleteKey",(HKEY)h,NULL,NULL,0);
    END_NT(nt_delete_key(h));
}
static nb_status NTAPI trace_close(HANDLE h) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_registry_trace_enabled() && nb_reg_trace_known((HKEY)h)?nb_reg_trace_begin("NtClose",(HKEY)h,NULL,NULL,0):NULL;
    END_NT(nt_close(h));
}

#define BIND(name,hook) {name,L"ntdll.dll",hook,NULL}
static nb_binding bindings[]={
    BIND("NtOpenKey",trace_open),BIND("NtOpenKeyEx",trace_open_ex),BIND("NtCreateKey",trace_create),
    BIND("NtSetValueKey",trace_set),BIND("NtQueryValueKey",trace_query),BIND("NtEnumerateKey",trace_enum_key),
    BIND("NtEnumerateValueKey",trace_enum_value),BIND("NtQueryKey",trace_query_key),
    BIND("NtDeleteValueKey",trace_delete_value),BIND("NtDeleteKey",trace_delete_key),BIND("NtClose",trace_close)
};
static FARPROC original(const char *name) {
    for(unsigned i=0;i<sizeof(bindings)/sizeof(*bindings);i++) if(!strcmp(bindings[i].name,name)) return bindings[i].original;
    return NULL;
}
nb_binding *nb_native_bindings(unsigned *count) { *count=(unsigned)(sizeof(bindings)/sizeof(*bindings)); return bindings; }
unsigned nb_native_initialize(void) {
    HANDLE token; DWORD size=0; LPWSTR sid=NULL;
    if(!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY,&token)) return GetLastError();
    GetTokenInformation(token,TokenUser,NULL,0,&size);
    TOKEN_USER *user=malloc(size); unsigned st=ERROR_NOT_ENOUGH_MEMORY;
    if(user && GetTokenInformation(token,TokenUser,user,size,&size) && ConvertSidToStringSidW(user->User.Sid,&sid)) {
        if(wcslen(sid)+16>=256) st=ERROR_INVALID_PARAMETER;
        else { wcscpy(current_user,L"\\Registry\\User\\"); wcscat(current_user,sid); st=0; }
    }
    if(sid) LocalFree(sid);
    free(user); CloseHandle(token); return st;
}
