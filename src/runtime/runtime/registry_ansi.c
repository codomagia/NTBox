#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include "hooks.h"
#include "registry_original.h"
#include "registry_bridge.h"

static wchar_t *name_wide(LPCSTR input,unsigned *error) {
    if(!input) return NULL;
    int count=MultiByteToWideChar(CP_ACP,0,input,-1,NULL,0);
    if(!count) { *error=GetLastError(); return NULL; }
    wchar_t *out=malloc((size_t)count*sizeof(wchar_t));
    if(!out) { *error=ERROR_NOT_ENOUGH_MEMORY; return NULL; }
    if(!MultiByteToWideChar(CP_ACP,0,input,-1,out,count)) { *error=GetLastError(); free(out); return NULL; }
    return out;
}
static LSTATUS finish(nb_file_event *event,LSTATUS result,DWORD error) {
    nb_file_trace_end(event,result==0,(DWORD)result,error,0,0); SetLastError(error); return result;
}
static LSTATUS WINAPI open_a(HKEY root,LPCSTR sub,DWORD options,REGSAM access,PHKEY out) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(sub,&error);
    nb_file_event *event=nb_reg_trace_begin("RegOpenKeyExA",root,wide,NULL,access);
    LSTATUS result=nb_capture?0:(LSTATUS)error;
    if(!result) {
        int mapped=nb_reg_mapped(root,wide); SetLastError(saved);
        if(mapped) result=mapped<0?-mapped:nb_reg_open(root,wide,options,access,out);
        else {
            result=RegOpenKeyExA(root,sub,options,access,out);
            if(!result) { DWORD last=GetLastError(); unsigned tracked=nb_reg_track(root,wide,*out,access);
                if(!nb_capture) { result=tracked; if(result) RegCloseKey(*out); } SetLastError(last); }
        }
        saved=GetLastError();
    }
    free(wide); return finish(event,result,saved);
}
static LSTATUS WINAPI create_a(HKEY root,LPCSTR sub,DWORD reserved,LPSTR cls,DWORD options,REGSAM access,
    const LPSECURITY_ATTRIBUTES attrs,PHKEY out,LPDWORD disposition) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(sub,&error);
    nb_file_event *event=nb_reg_trace_begin("RegCreateKeyExA",root,wide,NULL,access);
    LSTATUS result=nb_capture?0:(LSTATUS)error;
    if(!result) {
        int mapped=nb_reg_mapped(root,wide); SetLastError(saved);
        if(mapped<0) result=-mapped;
        else if(mapped) result=reserved || cls || attrs || options?ERROR_NOT_SUPPORTED:nb_reg_create(root,wide,access,out,disposition);
        else {
            result=RegCreateKeyExA(root,sub,reserved,cls,options,access,attrs,out,disposition);
            if(!result) { DWORD last=GetLastError(); unsigned tracked=nb_reg_track(root,wide,*out,access);
                if(!nb_capture) { result=tracked; if(result) RegCloseKey(*out); } SetLastError(last); }
        }
        saved=GetLastError();
    }
    free(wide); return finish(event,result,saved);
}
static int string_type(DWORD type) { return type==REG_SZ || type==REG_EXPAND_SZ || type==REG_MULTI_SZ; }
static LSTATUS WINAPI set_a(HKEY h,LPCSTR name,DWORD reserved,DWORD type,const BYTE *data,DWORD bytes) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(name,&error);
    nb_file_event *event=nb_reg_trace_begin("RegSetValueExA",h,NULL,wide?wide:L"",0);
    nb_registry_trace_number(event,"type",type); nb_registry_trace_number(event,"bytes",bytes);
    LSTATUS result=nb_capture?0:(LSTATUS)error; wchar_t *converted=NULL;
    if(!result) {
        SetLastError(saved);
        if(!nb_reg_tagged(h)) result=RegSetValueExA(h,name,reserved,type,data,bytes);
        else if(reserved || (bytes && !data)) result=ERROR_INVALID_PARAMETER;
        else if(string_type(type) && bytes) {
            if(bytes>INT_MAX) result=ERROR_MORE_DATA;
            else {
                int count=MultiByteToWideChar(CP_ACP,0,(LPCSTR)data,(int)bytes,NULL,0);
                if(!count) result=(LSTATUS)GetLastError();
                else if(count>2048) result=ERROR_MORE_DATA;
                else {
                    converted=malloc((size_t)count*sizeof(wchar_t));
                    if(!converted) result=ERROR_NOT_ENOUGH_MEMORY;
                    else if(!MultiByteToWideChar(CP_ACP,0,(LPCSTR)data,(int)bytes,converted,count)) result=(LSTATUS)GetLastError();
                    else result=nb_reg_set(h,wide,type,(BYTE*)converted,(DWORD)count*2);
                }
            }
        } else result=nb_reg_set(h,wide,type,data,bytes);
        saved=GetLastError();
    }
    free(converted); free(wide); return finish(event,result,saved);
}
static LSTATUS WINAPI query_a(HKEY h,LPCSTR name,LPDWORD reserved,LPDWORD type,LPBYTE data,LPDWORD bytes) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(name,&error);
    nb_file_event *event=nb_reg_trace_begin("RegQueryValueExA",h,NULL,wide?wide:L"",0);
    LSTATUS result=nb_capture?0:(LSTATUS)error; BYTE *converted=NULL;
    if(!result) {
        SetLastError(saved);
        if(!nb_reg_tagged(h)) result=RegQueryValueExA(h,name,reserved,type,data,bytes);
        else if(reserved || (data && !bytes)) result=ERROR_INVALID_PARAMETER;
        else {
            union { wchar_t align; BYTE data[4096]; } raw; DWORD kind=0,size=sizeof(raw.data);
            result=nb_reg_query(h,wide,&kind,raw.data,&size);
            if(!result) {
                DWORD needed=size; const BYTE *source=raw.data;
                if(string_type(kind) && size) {
                    if(size%2) result=ERROR_INVALID_DATA;
                    else {
                        int count=WideCharToMultiByte(CP_ACP,0,(wchar_t*)raw.data,(int)(size/2),NULL,0,NULL,NULL);
                        if(!count) result=(LSTATUS)GetLastError();
                        else {
                            needed=(DWORD)count; converted=malloc(needed);
                            if(!converted) result=ERROR_NOT_ENOUGH_MEMORY;
                            else if(!WideCharToMultiByte(CP_ACP,0,(wchar_t*)raw.data,(int)(size/2),(LPSTR)converted,count,NULL,NULL)) result=(LSTATUS)GetLastError();
                            else source=converted;
                        }
                    }
                }
                if(!result) {
                    DWORD capacity=bytes?*bytes:0; if(bytes) *bytes=needed; if(type) *type=kind;
                    nb_registry_trace_number(event,"type",kind); nb_registry_trace_number(event,"bytes",needed);
                    if(data && capacity<needed) result=ERROR_MORE_DATA;
                    else if(data && needed) memcpy(data,source,needed);
                }
            }
        }
        saved=GetLastError();
    }
    free(converted); free(wide); return finish(event,result,saved);
}
static LSTATUS WINAPI delete_value_a(HKEY h,LPCSTR name) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(name,&error);
    nb_file_event *event=nb_reg_trace_begin("RegDeleteValueA",h,NULL,wide?wide:L"",0);
    LSTATUS result=nb_capture?0:(LSTATUS)error;
    if(!result) { SetLastError(saved); result=nb_reg_tagged(h)?nb_reg_delete_value(h,wide):RegDeleteValueA(h,name); saved=GetLastError(); }
    free(wide); return finish(event,result,saved);
}
static LSTATUS delete_key_ansi(HKEY h,LPCSTR sub,REGSAM view,DWORD reserved,int extended) {
    DWORD saved=GetLastError(); unsigned error=0; wchar_t *wide=name_wide(sub,&error);
    nb_file_event *event=nb_reg_trace_begin(extended?"RegDeleteKeyExA":"RegDeleteKeyA",h,wide,NULL,view);
    LSTATUS result=nb_capture?0:(LSTATUS)error;
    if(!result) {
        int mapped=nb_reg_mapped(h,wide); SetLastError(saved);
        if(mapped<0) result=-mapped;
        else if(extended) result=mapped?nb_reg_delete_key_ex(h,wide,view,reserved):RegDeleteKeyExA(h,sub,view,reserved);
        else result=mapped?nb_reg_delete_key(h,wide):RegDeleteKeyA(h,sub);
        saved=GetLastError();
    }
    free(wide); return finish(event,result,saved);
}
static LSTATUS WINAPI delete_key_a(HKEY h,LPCSTR sub) {
    return delete_key_ansi(h,sub,0,0,0);
}
static LSTATUS WINAPI delete_key_ex_a(HKEY h,LPCSTR sub,REGSAM view,DWORD reserved) {
    return delete_key_ansi(h,sub,view,reserved,1);
}
#define B(name,hook) {name,L"advapi32.dll",hook,NULL}
static nb_binding bindings[]={B("RegOpenKeyExA",open_a),B("RegCreateKeyExA",create_a),B("RegQueryValueExA",query_a),
    B("RegSetValueExA",set_a),B("RegDeleteValueA",delete_value_a),B("RegDeleteKeyA",delete_key_a),B("RegDeleteKeyExA",delete_key_ex_a)};
nb_binding *nb_ansi_registry_bindings(unsigned *count) { *count=sizeof(bindings)/sizeof(*bindings); return bindings; }
