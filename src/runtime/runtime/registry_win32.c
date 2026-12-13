#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "client.h"
#include "hooks.h"
#include "registry_original.h"
#include "registry_bridge.h"
#include "file_trace.h"

/* Registry adapter; module IAT/loader dispatch lives in modules.c. */
typedef struct { HKEY token; uint32_t remote; REGSAM access; unsigned view; wchar_t path[512]; } local_key;
static local_key keys[1024];
static local_key host_keys[1024];
static SRWLOCK lock=SRWLOCK_INIT;
static uintptr_t serial=1;
static wchar_t (*owned)[512],pipe_name[128];
static unsigned owned_count;
static unsigned char session[32];
static int active;
int nb_capture;
#ifdef _WIN64
#define TOKEN_BASE ((uintptr_t)0x4e42000000000000ull)
#define DEFAULT_VIEW 64u
#else
#define TOKEN_BASE ((uintptr_t)0x4e000000u)
#define DEFAULT_VIEW 32u
#endif
static int tagged(HKEY h) { return !nb_capture && ((uintptr_t)h & ~(uintptr_t)0xffffff)==TOKEN_BASE; }
/* Win32 callers can zero-extend predefined 32-bit IDs on x64, while winreg.h
 * sign-extends them. Accept those two exact forms; never truncate real handles. */
static int predefined(HKEY value,HKEY canonical) {
    return value==canonical || (uintptr_t)value==(uintptr_t)(uint32_t)(uintptr_t)canonical;
}
static local_key *find(HKEY h) { if(!h) return NULL; for(unsigned i=0;i<1024;i++) if(keys[i].token==h) return &keys[i]; return NULL; }
static int owns(const wchar_t *path) {
    for(unsigned i=0;i<owned_count;i++) {
        size_t n=wcslen(owned[i]);
        if(!_wcsnicmp(path,owned[i],n) && (path[n]==0 || path[n]=='\\')) return 1;
    }
    return 0;
}
static unsigned call(nb_message *m) {
    nb_message response;
    unsigned previous=nb_registry_context_enter(2);
    if(previous==TLS_OUT_OF_INDEXES) return ERROR_NOT_ENOUGH_MEMORY;
    unsigned st=nb_request(pipe_name,session,m,&response,5000);
    nb_registry_context_restore(previous);
    if(!st) { *m=response; st=response.magic; }
    return st;
}
/* lock held for path and local-handle lookup; host handles stay with Windows. */
static int route(HKEY root,LPCWSTR sub,wchar_t out[512],unsigned *view) {
    out[0]=0;
    const wchar_t *base=NULL; wchar_t resolved[512]; local_key *parent=find(root);
    local_key *host=NULL;
    for(unsigned i=0;root && i<1024;i++) if(host_keys[i].token==root) { host=&host_keys[i]; break; }
    if(parent) { base=parent->path; *view=parent->view; }
    else if(tagged(root)) return -ERROR_INVALID_HANDLE;
    else if(host) { base=host->path; *view=host->view; }
    else if(predefined(root,HKEY_CURRENT_USER)) base=L"HKEY_CURRENT_USER";
    else if(predefined(root,HKEY_LOCAL_MACHINE)) base=L"HKEY_LOCAL_MACHINE";
    else if(predefined(root,HKEY_CLASSES_ROOT)) base=L"HKEY_CLASSES_ROOT";
    else if(!nb_capture && nb_reg_resolve_host(root,resolved,view)) base=resolved;
    else return 0;
    if(!sub) sub=L"";
    size_t base_chars=wcslen(base),sub_chars=wcslen(sub);
    if(sub_chars && sub[0]!='\\') while(sub_chars && sub[sub_chars-1]=='\\') sub_chars--;
    if(base_chars+sub_chars+2>512) return -ERROR_FILENAME_EXCED_RANGE;
    memcpy(out,base,base_chars*2); size_t at=base_chars;
    if(sub_chars) {
        out[at++]='\\';
        /* Collapse repeated internal separators for routing and broker paths.
         * Preserve leading separators: their native API semantics differ. */
        int normalize=sub[0]!='\\';
        for(size_t i=0;i<sub_chars;i++) {
            if(normalize && sub[i]=='\\' && i && sub[i-1]=='\\') continue;
            out[at++]=sub[i];
        }
    }
    out[at]=0;
    if(!nb_capture && (parent || owns(out))) return 1;
    return 0;
}
static unsigned remember_host(HKEY root,LPCWSTR sub,HKEY handle,REGSAM access) {
    wchar_t path[512]; unsigned view=DEFAULT_VIEW;
    AcquireSRWLockExclusive(&lock); int mapped=route(root,sub,path,&view);
    if(mapped<0) { ReleaseSRWLockExclusive(&lock); return nb_capture?0:(unsigned)-mapped; }
    if(!*path) { ReleaseSRWLockExclusive(&lock); return 0; }
    if(access&KEY_WOW64_32KEY) view=32;
    if(access&KEY_WOW64_64KEY) view=64;
    for(unsigned i=0;i<1024;i++) if(host_keys[i].token==handle || !host_keys[i].token) {
        host_keys[i].token=handle; host_keys[i].view=view; wcscpy(host_keys[i].path,path);
        ReleaseSRWLockExclusive(&lock); return 0;
    }
    ReleaseSRWLockExclusive(&lock); return nb_capture?0:ERROR_TOO_MANY_OPEN_FILES;
}
static LSTATUS open_virtual(HKEY root,LPCWSTR sub,DWORD options,REGSAM access,PHKEY result,LPDWORD disposition,int create) {
    wchar_t path[512]; unsigned view=DEFAULT_VIEW;
    AcquireSRWLockExclusive(&lock);
    int mapped=route(root,sub,path,&view);
    if(mapped<=0) { ReleaseSRWLockExclusive(&lock); return mapped<0?-mapped:ERROR_NOT_SUPPORTED; }
    if(!result || options || ((access&KEY_WOW64_32KEY)&&(access&KEY_WOW64_64KEY))) {
        ReleaseSRWLockExclusive(&lock); return ERROR_INVALID_PARAMETER;
    }
    if(access&KEY_WOW64_32KEY) view=32;
    if(access&KEY_WOW64_64KEY) view=64;
    unsigned slot=1024;
    for(unsigned i=0;i<1024;i++) if(!keys[i].token) { slot=i; break; }
    if(slot==1024 || serial>0xffffff) { ReleaseSRWLockExclusive(&lock); return ERROR_TOO_MANY_OPEN_FILES; }
    nb_message m={0}; m.op=create?NB_CREATE:NB_OPEN; m.view=view; wcscpy(m.path,path);
    unsigned st=call(&m);
    if(!st) {
        local_key *k=&keys[slot]; k->token=(HKEY)(TOKEN_BASE+serial++); k->remote=m.handle;
        k->view=view; k->access=(access&MAXIMUM_ALLOWED)?((access&~MAXIMUM_ALLOWED)|KEY_ALL_ACCESS):access;
        wcscpy(k->path,path); *result=k->token;
        if(disposition) *disposition=m.index?REG_CREATED_NEW_KEY:REG_OPENED_EXISTING_KEY;
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
static int mapped_path(HKEY root,LPCWSTR sub) {
    wchar_t path[512]; unsigned view=DEFAULT_VIEW;
    AcquireSRWLockExclusive(&lock); int result=route(root,sub,path,&view); ReleaseSRWLockExclusive(&lock);
    return nb_capture?0:result;
}
static LSTATUS WINAPI impl_open(HKEY root,LPCWSTR sub,DWORD options,REGSAM access,PHKEY result) {
    int mapped=nb_capture?0:mapped_path(root,sub);
    if(!mapped) {
        LSTATUS st=RegOpenKeyExW(root,sub,options,access,result);
        if(!st) { DWORD error=GetLastError(); unsigned tracked=remember_host(root,sub,*result,access);
            if(!nb_capture) { st=tracked; if(st) RegCloseKey(*result); } SetLastError(error); }
        return st;
    }
    if(mapped<0) return -mapped;
    return open_virtual(root,sub,options,access,result,NULL,0);
}
static LSTATUS WINAPI impl_create(HKEY root,LPCWSTR sub,DWORD reserved,LPWSTR cls,DWORD options,REGSAM access,
    const LPSECURITY_ATTRIBUTES attrs,PHKEY result,LPDWORD disposition) {
    int mapped=nb_capture?0:mapped_path(root,sub);
    if(!mapped) {
        LSTATUS st=RegCreateKeyExW(root,sub,reserved,cls,options,access,attrs,result,disposition);
        if(!st) { DWORD error=GetLastError(); unsigned tracked=remember_host(root,sub,*result,access);
            if(!nb_capture) { st=tracked; if(st) RegCloseKey(*result); } SetLastError(error); }
        return st;
    }
    if(mapped<0) return -mapped;
    if(reserved || cls || attrs || options) return ERROR_NOT_SUPPORTED;
    return open_virtual(root,sub,0,access,result,disposition,1);
}
static LSTATUS WINAPI impl_set(HKEY h,LPCWSTR name,DWORD reserved,DWORD type,const BYTE *data,DWORD size) {
    if(!tagged(h)) return RegSetValueExW(h,name,reserved,type,data,size);
    if(reserved || (size && !data) || (name && wcslen(name)>=128)) return ERROR_INVALID_PARAMETER;
    if(size>4096) return ERROR_MORE_DATA;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h);
    unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_SET_VALUE) {
            nb_message m={0}; m.op=NB_SET; m.handle=k->remote; m.type=type; m.size=size;
            if(name) wcscpy(m.name,name);
            if(size) memcpy(m.data,data,size);
            st=call(&m);
        }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
static LSTATUS WINAPI impl_query(HKEY h,LPCWSTR name,LPDWORD reserved,LPDWORD type,LPBYTE data,LPDWORD size) {
    if(!tagged(h)) return RegQueryValueExW(h,name,reserved,type,data,size);
    if(reserved || !size || (name && wcslen(name)>=128)) return ERROR_INVALID_PARAMETER;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_QUERY_VALUE) {
            nb_message m={0}; m.op=NB_QUERY; m.handle=k->remote;
            if(name) wcscpy(m.name,name);
            st=call(&m);
            if(!st) {
                DWORD capacity=*size; *size=m.size; if(type) *type=m.type;
                if(data && capacity<m.size) st=ERROR_MORE_DATA;
                else if(data && m.size) memcpy(data,m.data,m.size);
            }
        }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
static LSTATUS WINAPI impl_close(HKEY h) {
    if(!tagged(h)) {
        AcquireSRWLockExclusive(&lock); LSTATUS st=RegCloseKey(h);
        if(!st) for(unsigned i=0;i<1024;i++) if(host_keys[i].token==h) memset(&host_keys[i],0,sizeof(host_keys[i]));
        ReleaseSRWLockExclusive(&lock); return st;
    }
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) { nb_message m={0}; m.op=NB_CLOSE; m.handle=k->remote; st=call(&m); if(!st) memset(k,0,sizeof(*k)); }
    ReleaseSRWLockExclusive(&lock); return st;
}
static LSTATUS WINAPI impl_delete_value(HKEY h,LPCWSTR name) {
    if(!tagged(h)) return RegDeleteValueW(h,name);
    if(name && wcslen(name)>=128) return ERROR_INVALID_PARAMETER;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_SET_VALUE) { nb_message m={0}; m.op=NB_DELETE_VALUE; m.handle=k->remote;
            if(name) wcscpy(m.name,name); st=call(&m); }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
static LSTATUS delete_virtual_key(HKEY root,LPCWSTR sub,REGSAM view) {
    HKEY h=NULL; unsigned st=open_virtual(root,sub,0,DELETE|view,&h,NULL,0);
    if(st) return st;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h);
    nb_message m={0}; m.op=NB_DELETE_KEY; m.handle=k->remote; st=call(&m);
    ReleaseSRWLockExclusive(&lock); (void)impl_close(h); return st;
}
static LSTATUS WINAPI impl_delete_key(HKEY root,LPCWSTR sub) {
    int mapped=mapped_path(root,sub);
    if(!mapped) return RegDeleteKeyW(root,sub);
    if(mapped<0) return -mapped;
    return delete_virtual_key(root,sub,0);
}
LSTATUS nb_reg_delete_key_ex(HKEY root,LPCWSTR sub,REGSAM view,DWORD reserved) {
    if(!sub || !*sub || reserved || (view&~(KEY_WOW64_32KEY|KEY_WOW64_64KEY)))
        return ERROR_INVALID_PARAMETER;
    return delete_virtual_key(root,sub,view);
}
static LSTATUS WINAPI impl_enum_key(HKEY h,DWORD index,LPWSTR name,LPDWORD chars,LPDWORD reserved,
    LPWSTR cls,LPDWORD cls_chars,PFILETIME time) {
    if(!tagged(h)) return RegEnumKeyExW(h,index,name,chars,reserved,cls,cls_chars,time);
    if(reserved || !name || !chars) return ERROR_INVALID_PARAMETER;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_ENUMERATE_SUB_KEYS) {
            nb_message m={0}; m.op=NB_ENUM_KEY; m.handle=k->remote; m.index=index; st=call(&m);
            if(!st) {
                DWORD need=(DWORD)wcslen(m.name);
                if(*chars<=need) { *chars=need+1; st=ERROR_MORE_DATA; }
                else { wcscpy(name,m.name); *chars=need;
                    if(cls_chars) { if(cls && *cls_chars) *cls=0; *cls_chars=0; }
                    if(time) memset(time,0,sizeof(*time)); }
            }
        }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
static LSTATUS WINAPI impl_enum_value(HKEY h,DWORD index,LPWSTR name,LPDWORD chars,LPDWORD reserved,
    LPDWORD type,LPBYTE data,LPDWORD bytes) {
    if(!tagged(h)) return RegEnumValueW(h,index,name,chars,reserved,type,data,bytes);
    if(reserved || !name || !chars || (data && !bytes)) return ERROR_INVALID_PARAMETER;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_QUERY_VALUE) {
            nb_message m={0}; m.op=NB_ENUM_VALUE; m.handle=k->remote; m.index=index; st=call(&m);
            if(!st) {
                DWORD need=(DWORD)wcslen(m.name);
                if(*chars<=need) { *chars=need+1; st=ERROR_MORE_DATA; }
                else {
                    wcscpy(name,m.name); *chars=need; if(type) *type=m.type;
                    if(bytes) {
                        m.op=NB_QUERY; m.handle=k->remote; st=call(&m);
                        if(!st) {
                            DWORD capacity=*bytes; *bytes=m.size;
                            if(data && capacity<m.size) st=ERROR_MORE_DATA;
                            else if(data && m.size) memcpy(data,m.data,m.size);
                        }
                    }
                }
            }
        }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}

static LSTATUS WINAPI impl_info(HKEY h,LPWSTR cls,LPDWORD cls_chars,LPDWORD reserved,
    LPDWORD subkeys,LPDWORD max_subkey,LPDWORD max_class,LPDWORD values,
    LPDWORD max_value,LPDWORD max_bytes,LPDWORD security,PFILETIME time) {
    if(!tagged(h)) return RegQueryInfoKeyW(h,cls,cls_chars,reserved,subkeys,max_subkey,max_class,
        values,max_value,max_bytes,security,time);
    if(reserved || (cls && !cls_chars)) return ERROR_INVALID_PARAMETER;
    /* Profiles do not store security descriptors. Never invent a descriptor size. */
    if(security) return ERROR_NOT_SUPPORTED;
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&KEY_QUERY_VALUE) {
            nb_message m={0}; m.op=NB_INFO; m.handle=k->remote; st=call(&m);
            if(!st) {
                uint32_t info[5]; memcpy(info,m.data,sizeof(info));
                DWORD capacity=cls && cls_chars?*cls_chars:0;
                if(subkeys) *subkeys=info[0]; if(max_subkey) *max_subkey=info[1];
                if(values) *values=info[2]; if(max_value) *max_value=info[3];
                if(max_bytes) *max_bytes=info[4]; if(max_class) *max_class=0;
                if(time) memset(time,0,sizeof(*time));
                if(cls_chars) *cls_chars=0;
                if(cls && capacity) *cls=0;
            }
        }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
/* Snapshot identities before the call; serialization never holds registry lock. */
nb_file_event *nb_reg_trace_begin(const char *api,HKEY h,LPCWSTR sub,LPCWSTR value,REGSAM access) {
    if(!nb_registry_trace_enabled()) return NULL;
    DWORD saved=GetLastError(); wchar_t path[512]; unsigned view=DEFAULT_VIEW;
    AcquireSRWLockExclusive(&lock); int mapped=route(h,sub,path,&view); ReleaseSRWLockExclusive(&lock);
    if(access&KEY_WOW64_32KEY) view=32;
    if(access&KEY_WOW64_64KEY) view=64;
    if((access&KEY_WOW64_32KEY) && (access&KEY_WOW64_64KEY)) view=0;
    nb_file_event *event=nb_registry_trace_begin(api,*path?path:NULL,value,*path?view:0,
        mapped>0?"virtual":mapped<0 && !nb_capture?"invalid":*path?"host":"unknown",h);
    if(access) nb_registry_trace_number(event,"access_mask",access);
    SetLastError(saved); return event;
}
int nb_reg_trace_known(HKEY h) {
    wchar_t path[512]; unsigned view=DEFAULT_VIEW;
    AcquireSRWLockExclusive(&lock); int mapped=route(h,NULL,path,&view); ReleaseSRWLockExclusive(&lock);
    return mapped!=0 || *path;
}
#define TRACE(body) DWORD saved=GetLastError(); body; SetLastError(saved)
#define FINISH(expr) SetLastError(saved); LSTATUS result=(expr); saved=GetLastError(); \
    nb_file_trace_end(event,result==0,(DWORD)result,saved,0,0); SetLastError(saved); return result
static LSTATUS WINAPI hook_open(HKEY h,LPCWSTR sub,DWORD options,REGSAM access,PHKEY out) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegOpenKeyExW",h,sub,NULL,access));
    FINISH(impl_open(h,sub,options,access,out));
}
static LSTATUS WINAPI hook_user_classes(HANDLE token,DWORD options,REGSAM access,PHKEY out) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegOpenUserClassesRoot",HKEY_CLASSES_ROOT,L"",NULL,access));
    SetLastError(saved);LSTATUS result=RegOpenUserClassesRoot(token,options,access,out);saved=GetLastError();
    if(!result && out && !options && nb_reg_current_user_token(token)) {
        unsigned tracked=remember_host(HKEY_CLASSES_ROOT,L"",*out,access);
        if(!nb_capture && tracked) { RegCloseKey(*out);result=tracked; }
    }
    nb_file_trace_end(event,result==0,(DWORD)result,saved,0,0);SetLastError(saved);return result;
}
static LSTATUS get_value(HKEY root,LPCWSTR sub,LPCWSTR name,DWORD flags,LPDWORD type,PVOID data,LPDWORD size) {
    int mapped=nb_capture?0:mapped_path(root,sub);
    if(!mapped) return RegGetValueW(root,sub,name,flags,type,data,size);
    DWORD capacity=data && size?*size:0;LSTATUS result=0;HKEY key=root;int close=0;
    DWORD allowed=flags&RRF_RT_ANY,view=flags&(RRF_SUBKEY_WOW6464KEY|RRF_SUBKEY_WOW6432KEY);
    if(mapped<0) result=-mapped;
    else if(!allowed || (data && !size) || view==(RRF_SUBKEY_WOW6464KEY|RRF_SUBKEY_WOW6432KEY) ||
        (flags&~(RRF_RT_ANY|RRF_SUBKEY_WOW6464KEY|RRF_SUBKEY_WOW6432KEY|RRF_NOEXPAND|RRF_ZEROONFAILURE))) result=ERROR_INVALID_PARAMETER;
    if(!result && sub && (*sub || view)) {
        REGSAM access=KEY_QUERY_VALUE;
        if(view&RRF_SUBKEY_WOW6464KEY) access|=KEY_WOW64_64KEY;
        if(view&RRF_SUBKEY_WOW6432KEY) access|=KEY_WOW64_32KEY;
        result=impl_open(root,sub,0,access,&key);close=!result;
    }
    BYTE bytes[4100]={0};DWORD count=4096,kind=0;
    if(!result) result=impl_query(key,name,NULL,&kind,bytes,&count);
    if(close) (void)impl_close(key);
    if(!result && (kind==REG_SZ || kind==REG_EXPAND_SZ || kind==REG_MULTI_SZ)) {
        {
            count&=~1u; /* W APIs consume complete UTF-16 code units. Raw query bytes remain unchanged. */
            unsigned terminators=kind==REG_MULTI_SZ?2:1;
            for(unsigned i=0;i<terminators;i++) {
                if(count<2*(i+1) || bytes[count-2*(i+1)] || bytes[count-2*(i+1)+1]) {
                    bytes[count++]=0;bytes[count++]=0;
                }
            }
        }
    }
    wchar_t *expanded=NULL;const BYTE *value=bytes;
    if(!result && kind==REG_EXPAND_SZ && !(flags&RRF_NOEXPAND)) {
        DWORD chars=ExpandEnvironmentStringsW((LPCWSTR)bytes,NULL,0);
        if(!chars || chars>32768) result=chars?ERROR_MORE_DATA:GetLastError();
        else {
            expanded=malloc((size_t)chars*2);
            if(!expanded) result=ERROR_NOT_ENOUGH_MEMORY;
            else { DWORD copied=ExpandEnvironmentStringsW((LPCWSTR)bytes,expanded,chars);
                if(!copied || copied>chars) result=copied?ERROR_MORE_DATA:GetLastError();
                else { value=(const BYTE*)expanded;count=copied*2;kind=REG_SZ; }
            }
        }
    }
    DWORD mask=kind==REG_NONE?RRF_RT_REG_NONE:kind==REG_SZ?RRF_RT_REG_SZ:
        kind==REG_EXPAND_SZ?RRF_RT_REG_EXPAND_SZ:kind==REG_BINARY?RRF_RT_REG_BINARY:
        kind==REG_DWORD?RRF_RT_REG_DWORD:kind==REG_MULTI_SZ?RRF_RT_REG_MULTI_SZ:kind==REG_QWORD?RRF_RT_REG_QWORD:0;
    if(!result) {
        if(type) *type=kind;
        if(size) *size=count;
        if(allowed && allowed!=RRF_RT_ANY && !(allowed&mask)) result=ERROR_UNSUPPORTED_TYPE;
        else if(data && capacity<count) result=ERROR_MORE_DATA;
        else if(data && count) memcpy(data,value,count);
    }
    free(expanded);
    if(result && data && (flags&RRF_ZEROONFAILURE) && capacity) memset(data,0,capacity);
    return result;
}
static LSTATUS WINAPI hook_get_value(HKEY h,LPCWSTR sub,LPCWSTR name,DWORD flags,LPDWORD type,PVOID data,LPDWORD size) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegGetValueW",h,sub,name?name:L"",0));
    nb_registry_trace_number(event,"flags",flags);
    FINISH(get_value(h,sub,name,flags,type,data,size));
}
static LSTATUS WINAPI hook_create(HKEY h,LPCWSTR sub,DWORD reserved,LPWSTR cls,DWORD options,REGSAM access,
    const LPSECURITY_ATTRIBUTES attrs,PHKEY out,LPDWORD disposition) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegCreateKeyExW",h,sub,NULL,access));
    FINISH(impl_create(h,sub,reserved,cls,options,access,attrs,out,disposition));
}
static LSTATUS WINAPI hook_set(HKEY h,LPCWSTR name,DWORD reserved,DWORD type,const BYTE *data,DWORD size) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegSetValueExW",h,NULL,name?name:L"",0));
    nb_registry_trace_number(event,"type",type); nb_registry_trace_number(event,"bytes",size);
    FINISH(impl_set(h,name,reserved,type,data,size));
}
static LSTATUS WINAPI hook_query(HKEY h,LPCWSTR name,LPDWORD reserved,LPDWORD type,LPBYTE data,LPDWORD size) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegQueryValueExW",h,NULL,name?name:L"",0));
    SetLastError(saved); LSTATUS result=impl_query(h,name,reserved,type,data,size); saved=GetLastError();
    if(!result) { if(type) nb_registry_trace_number(event,"type",*type); if(size) nb_registry_trace_number(event,"bytes",*size); }
    nb_file_trace_end(event,result==0,(DWORD)result,saved,0,0); SetLastError(saved); return result;
}
static LSTATUS WINAPI hook_close(HKEY h) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegCloseKey",h,NULL,NULL,0)); FINISH(impl_close(h));
}
static LSTATUS WINAPI hook_delete_value(HKEY h,LPCWSTR name) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegDeleteValueW",h,NULL,name?name:L"",0)); FINISH(impl_delete_value(h,name));
}
static LSTATUS WINAPI hook_delete_key(HKEY h,LPCWSTR sub) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegDeleteKeyW",h,sub,NULL,0)); FINISH(impl_delete_key(h,sub));
}
static LSTATUS WINAPI hook_delete_key_ex(HKEY h,LPCWSTR sub,REGSAM view,DWORD reserved) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegDeleteKeyExW",h,sub,NULL,view));
    int mapped=mapped_path(h,sub);
    FINISH(mapped<0?-mapped:mapped?nb_reg_delete_key_ex(h,sub,view,reserved):RegDeleteKeyExW(h,sub,view,reserved));
}
static LSTATUS WINAPI hook_enum_key(HKEY h,DWORD index,LPWSTR name,LPDWORD chars,LPDWORD reserved,
    LPWSTR cls,LPDWORD cls_chars,PFILETIME time) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegEnumKeyExW",h,NULL,NULL,0));
    nb_registry_trace_number(event,"index",index);
    FINISH(impl_enum_key(h,index,name,chars,reserved,cls,cls_chars,time));
}
static LSTATUS WINAPI hook_enum_value(HKEY h,DWORD index,LPWSTR name,LPDWORD chars,LPDWORD reserved,
    LPDWORD type,LPBYTE data,LPDWORD bytes) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegEnumValueW",h,NULL,NULL,0));
    nb_registry_trace_number(event,"index",index);
    FINISH(impl_enum_value(h,index,name,chars,reserved,type,data,bytes));
}

static LSTATUS WINAPI hook_info(HKEY h,LPWSTR cls,LPDWORD cls_chars,LPDWORD reserved,
    LPDWORD subkeys,LPDWORD max_subkey,LPDWORD max_class,LPDWORD values,
    LPDWORD max_value,LPDWORD max_bytes,LPDWORD security,PFILETIME time) {
    TRACE(nb_file_event *event=nb_reg_trace_begin("RegQueryInfoKeyW",h,NULL,NULL,0));
    FINISH(impl_info(h,cls,cls_chars,reserved,subkeys,max_subkey,max_class,values,
        max_value,max_bytes,security,time));
}
#define REG_BIND(name,hook) {name,L"advapi32.dll",hook,NULL}
static nb_binding bindings[]={
    REG_BIND("RegOpenUserClassesRoot",hook_user_classes),
    REG_BIND("RegGetValueW",hook_get_value),
    REG_BIND("RegOpenKeyExW",hook_open),REG_BIND("RegCreateKeyExW",hook_create),REG_BIND("RegSetValueExW",hook_set),
    REG_BIND("RegQueryValueExW",hook_query),REG_BIND("RegCloseKey",hook_close),REG_BIND("RegDeleteValueW",hook_delete_value),
    REG_BIND("RegDeleteKeyW",hook_delete_key),REG_BIND("RegDeleteKeyExW",hook_delete_key_ex),REG_BIND("RegEnumKeyExW",hook_enum_key),REG_BIND("RegEnumValueW",hook_enum_value),
    REG_BIND("RegQueryInfoKeyW",hook_info)
};
int nb_reg_tagged(HANDLE h) { return tagged((HKEY)h); }
int nb_reg_mapped(HKEY h,LPCWSTR name) { return mapped_path(h,name); }
unsigned nb_reg_track(HKEY h,LPCWSTR name,HKEY result,REGSAM access) { return remember_host(h,name,result,access); }
void nb_reg_forget(HKEY h) {
    AcquireSRWLockExclusive(&lock);
    for(unsigned i=0;i<1024;i++) if(host_keys[i].token==h) memset(&host_keys[i],0,sizeof(host_keys[i]));
    ReleaseSRWLockExclusive(&lock);
}
LSTATUS nb_reg_open(HKEY h,LPCWSTR n,DWORD o,REGSAM a,PHKEY r) { return impl_open(h,n,o,a,r); }
LSTATUS nb_reg_create(HKEY h,LPCWSTR n,REGSAM a,PHKEY r,LPDWORD d) { return impl_create(h,n,0,NULL,0,a,NULL,r,d); }
LSTATUS nb_reg_set(HKEY h,LPCWSTR n,DWORD t,const BYTE *d,DWORD s) { return impl_set(h,n,0,t,d,s); }
LSTATUS nb_reg_query(HKEY h,LPCWSTR n,LPDWORD t,LPBYTE d,LPDWORD s) { return impl_query(h,n,NULL,t,d,s); }
LSTATUS nb_reg_close(HKEY h) { return impl_close(h); }
LSTATUS nb_reg_delete_value(HKEY h,LPCWSTR n) { return impl_delete_value(h,n); }
LSTATUS nb_reg_delete_key(HKEY h,LPCWSTR n) { return impl_delete_key(h,n); }
LSTATUS nb_reg_enum_key(HKEY h,DWORD i,LPWSTR n,LPDWORD c) { return impl_enum_key(h,i,n,c,NULL,NULL,NULL,NULL); }
LSTATUS nb_reg_enum_value(HKEY h,DWORD i,LPWSTR n,LPDWORD c,LPDWORD t,LPBYTE d,LPDWORD s) { return impl_enum_value(h,i,n,c,NULL,t,d,s); }
LSTATUS nb_reg_path(HKEY h,wchar_t path[512]) {
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        nb_message m={0}; m.op=NB_QUERY; m.handle=k->remote; st=call(&m);
        if(!st || st==ERROR_FILE_NOT_FOUND) { wcscpy(path,k->path); st=0; }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
LSTATUS nb_reg_delete_handle(HKEY h) {
    AcquireSRWLockExclusive(&lock); local_key *k=find(h); unsigned st=ERROR_INVALID_HANDLE;
    if(k) {
        st=ERROR_ACCESS_DENIED;
        if(k->access&DELETE) { nb_message m={0}; m.op=NB_DELETE_KEY; m.handle=k->remote; st=call(&m); }
    }
    ReleaseSRWLockExclusive(&lock); return st;
}
nb_binding *nb_registry_bindings(unsigned *count) {
    *count=(unsigned)(sizeof(bindings)/sizeof(*bindings)); return bindings;
}
__declspec(dllexport) DWORD WINAPI NtboxInitialize(LPVOID unused) {
    (void)unused;
    if(active) return 0;
    wchar_t mode[16];
    DWORD mode_size=GetEnvironmentVariableW(L"NTBOX_MODE",mode,16);
    if(mode_size && (mode_size>=16 || (wcscmp(mode,L"capture") && wcscmp(mode,L"portable")))) return ERROR_INVALID_PARAMETER;
    nb_capture=mode_size && !wcscmp(mode,L"capture");
    wchar_t path[32768];
    if(!nb_capture) {
        if(!GetEnvironmentVariableW(L"NTBOX_PIPE",pipe_name,128) || nb_session_from_environment(session) ||
            !GetEnvironmentVariableW(L"NTBOX_OWNED_FILE",path,32768)) return ERROR_INVALID_PARAMETER;
        FILE *f=_wfopen(path,L"rb"); if(!f) return ERROR_FILE_NOT_FOUND;
        uint32_t head[2];
        int ok=fread(head,1,8,f)==8 && head[0]==0x314f424e && head[1]>0 && head[1]<=16384;
        if(ok) {
            owned_count=head[1]; owned=calloc(owned_count,sizeof(*owned));
            ok=owned && fread(owned,sizeof(owned[0]),owned_count,f)==owned_count && fgetc(f)==EOF;
        }
        fclose(f); if(!ok) return ERROR_INVALID_DATA;
        for(unsigned i=0;i<owned_count;i++) {
            if(!owned[i][0] || owned[i][511]) return ERROR_INVALID_DATA;
            const wchar_t *suffix=NULL;
            if(!_wcsnicmp(owned[i],L"HKEY_CURRENT_USER\\",18)) suffix=owned[i]+18;
            else if(!_wcsnicmp(owned[i],L"HKEY_LOCAL_MACHINE\\",19)) suffix=owned[i]+19;
            else if(!_wcsnicmp(owned[i],L"HKEY_CLASSES_ROOT\\",18)) suffix=owned[i]+18;
            if(!suffix || !*suffix) return ERROR_INVALID_DATA;
        }
    }
    unsigned st=nb_capture?0:nb_state_access_initialize(); if(st) return st;
    st=nb_native_initialize(); if(st) return st;
    st=nb_process_initialize(); if(st) return st;
    st=nb_files_initialize(); if(st) return st;
    st=nb_capture?0:nb_com_initialize(); if(st) return st;
    st=nb_shell_initialize(); if(st) return st;
    st=nb_credentials_initialize(); if(st) return st;
    st=nb_modules_initialize(); if(st) return st;
    st=nb_registry_early_initialize(); if(st) return st;
    active=1;
    if(!SetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",L"registry-iat-v1")) return GetLastError();
    return 0;
}
/* Called only by the capture launcher's observer for its own job descendants.
 * Explicit context also covers children created with a replacement environment. */
__declspec(dllexport) DWORD WINAPI NtboxInitializeCapture(LPVOID argument) {
    if(active) return nb_capture?0:ERROR_ALREADY_EXISTS;
    LPCWSTR root=(LPCWSTR)argument;
    if(!root || !*root || wcslen(root)>=32768) return ERROR_INVALID_PARAMETER;
    if(!SetEnvironmentVariableW(L"NTBOX_MODE",L"capture") || !SetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root)) return GetLastError();
    SetEnvironmentVariableW(L"NTBOX_PIPE",NULL); SetEnvironmentVariableW(L"NTBOX_SESSION",NULL);
    SetEnvironmentVariableW(L"NTBOX_OWNED_FILE",NULL); SetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",NULL);
    return NtboxInitialize(NULL);
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
    (void)reserved;
    if(reason==DLL_PROCESS_ATTACH) DisableThreadLibraryCalls(module);
    return TRUE;
}
