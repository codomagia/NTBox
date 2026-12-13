/* Distinct ADVAPI32/KernelBase entries share routing, but retain their own
 * Windows originals. Nested calls during routing/IPC/logging bypass adapters. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
#include "hooks.h"

static DWORD provider_slot=TLS_OUT_OF_INDEXES;
static nb_binding aliases[32],adapters[32];
static unsigned alias_count,adapter_count;
static unsigned context(void) {
    DWORD saved=GetLastError();
    unsigned value=provider_slot==TLS_OUT_OF_INDEXES?0:(unsigned)(uintptr_t)TlsGetValue(provider_slot);
    SetLastError(saved);return value;
}
int nb_registry_context_internal(void) { return (context()&2)!=0; }
unsigned nb_registry_context_enter(unsigned provider) {
    DWORD saved=GetLastError();unsigned previous=context();
    if(provider==2) provider=previous&1; /* Internal broker work retains the caller's provider. */
    if(provider_slot==TLS_OUT_OF_INDEXES || !TlsSetValue(provider_slot,(LPVOID)(uintptr_t)(2|provider))) return TLS_OUT_OF_INDEXES;
    SetLastError(saved);return previous;
}
void nb_registry_context_restore(unsigned previous) {
    DWORD saved=GetLastError();TlsSetValue(provider_slot,(LPVOID)(uintptr_t)previous);SetLastError(saved);
}
static nb_binding *adapter(const char *name) {
    for(unsigned i=0;i<adapter_count;i++) if(!strcmp(adapters[i].name,name)) return &adapters[i];
    return NULL;
}
static FARPROC entry(unsigned provider,const char *name) {
    if(provider) for(unsigned i=0;i<alias_count;i++) if(!strcmp(aliases[i].name,name)) return aliases[i].original;
    nb_binding *found=adapter(name);return found?found->original:NULL;
}
#define CALL(provider,name,args) \
    DWORD saved=GetLastError(); \
    if(context()&2) { \
        FARPROC fn=nb_registry_trampoline(entry(provider,#name));SetLastError(saved); \
        return ((__typeof__(&name))(void*)fn) args; \
    } \
    unsigned previous=nb_registry_context_enter(provider); \
    if(previous==TLS_OUT_OF_INDEXES) return ERROR_NOT_ENOUGH_MEMORY; \
    SetLastError(saved); \
    LSTATUS result=((__typeof__(&name))(void*)adapter(#name)->hook) args; \
    saved=GetLastError();nb_registry_context_restore(previous);SetLastError(saved);return result
#define WRAP(name,params,args) \
    static LSTATUS WINAPI primary_##name params { CALL(0,name,args); } \
    static LSTATUS WINAPI base_##name params { CALL(1,name,args); }
WRAP(RegOpenKeyExW,(HKEY h,LPCWSTR n,DWORD o,REGSAM a,PHKEY r),(h,n,o,a,r))
WRAP(RegOpenUserClassesRoot,(HANDLE h,DWORD o,REGSAM a,PHKEY r),(h,o,a,r))
WRAP(RegGetValueW,(HKEY h,LPCWSTR sub,LPCWSTR n,DWORD f,LPDWORD t,PVOID d,LPDWORD s),(h,sub,n,f,t,d,s))
WRAP(RegOpenKeyExA,(HKEY h,LPCSTR n,DWORD o,REGSAM a,PHKEY r),(h,n,o,a,r))
WRAP(RegCreateKeyExW,(HKEY h,LPCWSTR n,DWORD r,LPWSTR cls,DWORD o,REGSAM a,LPSECURITY_ATTRIBUTES s,PHKEY k,LPDWORD d),(h,n,r,cls,o,a,s,k,d))
WRAP(RegCreateKeyExA,(HKEY h,LPCSTR n,DWORD r,LPSTR cls,DWORD o,REGSAM a,LPSECURITY_ATTRIBUTES s,PHKEY k,LPDWORD d),(h,n,r,cls,o,a,s,k,d))
WRAP(RegSetValueExW,(HKEY h,LPCWSTR n,DWORD r,DWORD t,const BYTE *d,DWORD s),(h,n,r,t,d,s))
WRAP(RegSetValueExA,(HKEY h,LPCSTR n,DWORD r,DWORD t,const BYTE *d,DWORD s),(h,n,r,t,d,s))
WRAP(RegQueryValueExW,(HKEY h,LPCWSTR n,LPDWORD r,LPDWORD t,LPBYTE d,LPDWORD s),(h,n,r,t,d,s))
WRAP(RegQueryValueExA,(HKEY h,LPCSTR n,LPDWORD r,LPDWORD t,LPBYTE d,LPDWORD s),(h,n,r,t,d,s))
WRAP(RegCloseKey,(HKEY h),(h))
WRAP(RegDeleteKeyW,(HKEY h,LPCWSTR n),(h,n))
WRAP(RegDeleteKeyA,(HKEY h,LPCSTR n),(h,n))
WRAP(RegDeleteKeyExW,(HKEY h,LPCWSTR n,REGSAM v,DWORD r),(h,n,v,r))
WRAP(RegDeleteKeyExA,(HKEY h,LPCSTR n,REGSAM v,DWORD r),(h,n,v,r))
WRAP(RegDeleteValueW,(HKEY h,LPCWSTR n),(h,n))
WRAP(RegDeleteValueA,(HKEY h,LPCSTR n),(h,n))
WRAP(RegEnumKeyExW,(HKEY h,DWORD i,LPWSTR n,LPDWORD c,LPDWORD r,LPWSTR cls,LPDWORD cc,PFILETIME t),(h,i,n,c,r,cls,cc,t))
WRAP(RegEnumValueW,(HKEY h,DWORD i,LPWSTR n,LPDWORD c,LPDWORD r,LPDWORD t,LPBYTE d,LPDWORD b),(h,i,n,c,r,t,d,b))
WRAP(RegQueryInfoKeyW,(HKEY h,LPWSTR cls,LPDWORD cc,LPDWORD r,LPDWORD sub,LPDWORD ms,LPDWORD mc,LPDWORD values,LPDWORD mv,LPDWORD mb,LPDWORD security,PFILETIME time),(h,cls,cc,r,sub,ms,mc,values,mv,mb,security,time))
#undef WRAP
#undef CALL
static struct { const char *name;void *primary,*secondary; } wrappers[]={
#define B(name) {#name,primary_##name,base_##name}
    B(RegOpenKeyExW),B(RegCreateKeyExW),B(RegSetValueExW),B(RegQueryValueExW),B(RegCloseKey),
    B(RegOpenUserClassesRoot),
    B(RegGetValueW),
    B(RegDeleteValueW),B(RegDeleteKeyW),B(RegDeleteKeyExW),B(RegEnumKeyExW),B(RegEnumValueW),B(RegQueryInfoKeyW),
    B(RegOpenKeyExA),B(RegCreateKeyExA),B(RegSetValueExA),B(RegQueryValueExA),B(RegDeleteValueA),B(RegDeleteKeyA),B(RegDeleteKeyExA)
#undef B
};
unsigned nb_registry_providers_initialize(void) {
    if((provider_slot=TlsAlloc())==TLS_OUT_OF_INDEXES) return ERROR_NOT_ENOUGH_MEMORY;
    HMODULE module=GetModuleHandleW(L"kernelbase.dll");
    unsigned wc,ac;nb_binding *wide=nb_registry_bindings(&wc),*ansi=nb_ansi_registry_bindings(&ac);
    if(wc+ac>32) return ERROR_INVALID_DATA;
    nb_binding *tables[]={wide,ansi};unsigned sizes[]={wc,ac};
    for(unsigned group=0;group<2;group++) for(unsigned i=0;i<sizes[group];i++) adapters[adapter_count++]=tables[group][i];
    for(unsigned i=0;i<sizeof(wrappers)/sizeof(*wrappers);i++) {
        nb_binding *original=adapter(wrappers[i].name);
        if(!original) return ERROR_INVALID_DATA;
        for(unsigned group=0;group<2;group++) for(unsigned j=0;j<sizes[group];j++)
            if(!strcmp(tables[group][j].name,wrappers[i].name)) tables[group][j].hook=wrappers[i].primary;
        FARPROC secondary=module?GetProcAddress(module,wrappers[i].name):NULL;
        if(!secondary) continue; /* Optional export: absent on some Windows versions. */
        int duplicate=0;
        for(unsigned j=0;j<adapter_count;j++) if(adapters[j].original==secondary) duplicate=1;
        if(!duplicate) aliases[alias_count++]=(nb_binding){wrappers[i].name,L"kernelbase.dll",wrappers[i].secondary,secondary};
    }
    return 0;
}
nb_binding *nb_registry_provider_bindings(unsigned *count) { *count=alias_count;return aliases; }
FARPROC nb_registry_provider_original(const char *name,FARPROC fallback) {
    if(context()&1) for(unsigned i=0;i<alias_count;i++) if(!strcmp(name,aliases[i].name)) return aliases[i].original;
    return fallback;
}
