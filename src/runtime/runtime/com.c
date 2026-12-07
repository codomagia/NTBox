#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "hooks.h"
#include "file_trace.h"

typedef struct { GUID clsid; wchar_t server[1024],manifest[1024]; } com_record;
_Static_assert(sizeof(com_record)==4112,"COM plan layout");
#define NB_COM_MAX 1024
static com_record *records;
static uint32_t *kinds;
static wchar_t (*runtimes)[32];
static HANDLE *contexts;
static PVOID volatile *servers; /* Keep activated DLLs alive for object lifetime. */
static unsigned count;
static wchar_t root[32768];
static void discard(void) {
    for(unsigned i=0;i<count;i++) if(contexts && contexts[i]) ReleaseActCtx(contexts[i]);
    HANDLE heap=GetProcessHeap();
    if(records) HeapFree(heap,0,records);
    if(kinds) HeapFree(heap,0,kinds);
    if(runtimes) HeapFree(heap,0,runtimes);
    if(contexts) HeapFree(heap,0,contexts);
    if(servers) HeapFree(heap,0,(PVOID)servers);
    records=NULL; kinds=NULL; runtimes=NULL; contexts=NULL; servers=NULL; count=0;
}
static int relative(const wchar_t *text) {
    if(!*text || text[0]=='\\' || text[0]=='/' || wcschr(text,':')) return 0;
    const wchar_t *part=text;
    for(const wchar_t *p=text;;p++) if(!*p || *p=='/' || *p=='\\') {
        if(p-part==2 && part[0]=='.' && part[1]=='.') return 0;
        if(!*p) break;
        part=p+1;
    }
    return 1;
}
static unsigned resolve(const wchar_t *text,wchar_t out[32768]) {
    if(!relative(text) || wcslen(root)+wcslen(text)+2>=32768) return ERROR_INVALID_DATA;
    wcscpy(out,root); wcscat(out,L"\\"); wcscat(out,text);
    for(wchar_t *p=out;*p;p++) if(*p=='/') *p='\\';
    return 0;
}
unsigned nb_com_initialize(void) {
    DWORD n=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768);
    if(!n || n>=32768) return ERROR_INVALID_PARAMETER;
    while(n && (root[n-1]=='\\' || root[n-1]=='/')) root[--n]=0;
    wchar_t source[32768],directory[32768];
    unsigned st=resolve(L".ntbox/com.bin",source); if(st) return st;
    FILE *f=_wfopen(source,L"rb");
    if(!f) { DWORD e=GetFileAttributesW(source); return e==INVALID_FILE_ATTRIBUTES &&
        (GetLastError()==ERROR_FILE_NOT_FOUND || GetLastError()==ERROR_PATH_NOT_FOUND)?0:ERROR_ACCESS_DENIED; }
    uint32_t head[2];
    int ok=fread(head,1,8,f)==8 && (head[0]==0x3143424e || head[0]==0x3243424e) && head[1]<=NB_COM_MAX;
    if(ok) {
        count=head[1];
        if(count) {
            HANDLE heap=GetProcessHeap();
            records=HeapAlloc(heap,HEAP_ZERO_MEMORY,count*sizeof(*records));
            kinds=HeapAlloc(heap,HEAP_ZERO_MEMORY,count*sizeof(*kinds));
            runtimes=HeapAlloc(heap,HEAP_ZERO_MEMORY,count*sizeof(*runtimes));
            contexts=HeapAlloc(heap,HEAP_ZERO_MEMORY,count*sizeof(*contexts));
            servers=HeapAlloc(heap,HEAP_ZERO_MEMORY,count*sizeof(*servers));
            if(!records || !kinds || !runtimes || !contexts || !servers) {
                fclose(f); discard(); return ERROR_NOT_ENOUGH_MEMORY;
            }
        }
        for(unsigned i=0;ok && i<count;i++) {
            if(head[0]==0x3243424e) {
                ok=fread(&kinds[i],4,1,f)==1 && fread(runtimes[i],64,1,f)==1;
                if(ok) ok=kinds[i]<=1 && !runtimes[i][31] &&
                    (kinds[i]?( !wcscmp(runtimes[i],L"v2.0.50727") || !wcscmp(runtimes[i],L"v4.0.30319")):!runtimes[i][0]);
            }
            if(ok) ok=fread(&records[i],sizeof(*records),1,f)==1;
        }
        if(ok) ok=fgetc(f)==EOF;
    }
    fclose(f); if(!ok) { discard(); return ERROR_INVALID_DATA; }
    for(unsigned i=0;i<count;i++) {
        if(records[i].server[1023] || records[i].manifest[1023]) { st=ERROR_INVALID_DATA; break; }
        for(unsigned j=0;j<i;j++) if(!memcmp(&records[i].clsid,&records[j].clsid,sizeof(GUID))) st=ERROR_INVALID_DATA;
        if(st) break;
        st=resolve(records[i].manifest,source); if(st) break;
        st=resolve(records[i].server,directory); if(st) break;
        wchar_t *last=wcsrchr(directory,'\\'); if(!last) { st=ERROR_INVALID_DATA; break; } *last=0;
        ACTCTXW act={0}; act.cbSize=sizeof(act); act.dwFlags=ACTCTX_FLAG_ASSEMBLY_DIRECTORY_VALID;
        act.lpSource=source; act.lpAssemblyDirectory=directory;
        contexts[i]=CreateActCtxW(&act);
        if(contexts[i]==INVALID_HANDLE_VALUE) { contexts[i]=NULL; st=GetLastError(); break; }
    }
    if(st) discard();
    return st;
}
static int owned(REFCLSID clsid) {
    if(clsid) for(unsigned i=0;i<count;i++) if(!memcmp(clsid,&records[i].clsid,sizeof(GUID))) return (int)i;
    return -1;
}
static HRESULT prepare(unsigned index,DWORD flags,ULONG_PTR *cookie) {
    ULONG_PTR context;
    HRESULT initialized=CoGetContextToken(&context);
    if(FAILED(initialized)) return initialized;
    if(!(flags&CLSCTX_INPROC_SERVER)) return REGDB_E_CLASSNOTREG;
    DWORD architecture=flags&(CLSCTX_ACTIVATE_32_BIT_SERVER|CLSCTX_ACTIVATE_64_BIT_SERVER);
    if(architecture==(CLSCTX_ACTIVATE_32_BIT_SERVER|CLSCTX_ACTIVATE_64_BIT_SERVER)) return E_INVALIDARG;
#ifdef _WIN64
    if(architecture==CLSCTX_ACTIVATE_32_BIT_SERVER) return REGDB_E_CLASSNOTREG;
#else
    if(architecture==CLSCTX_ACTIVATE_64_BIT_SERVER) return REGDB_E_CLASSNOTREG;
#endif
    if(!ActivateActCtx(contexts[index],cookie)) return HRESULT_FROM_WIN32(GetLastError());
    if(kinds[index]) {
        wchar_t plan[32768]; unsigned st=resolve(records[index].manifest,plan);
        if(!st && wcslen(plan)+12>=32768) st=ERROR_FILENAME_EXCED_RANGE;
        if(!st) wcscat(plan,L".assemblies");
        HRESULT hr=st?HRESULT_FROM_WIN32(st):nb_managed_prepare(root,runtimes[index],plan);
        if(SUCCEEDED(hr)) { st=nb_modules_patch(); if(st) hr=HRESULT_FROM_WIN32(st); }
        if(FAILED(hr)) DeactivateActCtx(0,*cookie);
        return hr;
    }
    if(!servers[index]) {
        wchar_t path[32768]; unsigned st=resolve(records[index].server,path);
        HMODULE module=st?NULL:LoadLibraryExW(path,NULL,LOAD_WITH_ALTERED_SEARCH_PATH);
        if(!module && !st) st=GetLastError();
        if(module) st=nb_modules_patch();
        if(st) { if(module) FreeLibrary(module); DeactivateActCtx(0,*cookie); return HRESULT_FROM_WIN32(st); }
        if(InterlockedCompareExchangePointer(&servers[index],module,NULL)) FreeLibrary(module);
    }
    return S_OK;
}
static HRESULT WINAPI impl_create(REFCLSID clsid,LPUNKNOWN outer,DWORD flags,REFIID iid,LPVOID *out) {
    int index=owned(clsid);
    if(index<0) return CoCreateInstance(clsid,outer,flags,iid,out);
    if(!out) return E_POINTER;
    *out=NULL;
    DWORD saved=GetLastError(); ULONG_PTR cookie; HRESULT hr=prepare((unsigned)index,flags,&cookie);
    if(FAILED(hr)) return hr;
    SetLastError(saved); hr=CoCreateInstance(clsid,outer,flags,iid,out); saved=GetLastError();
    DeactivateActCtx(0,cookie); SetLastError(saved); return hr;
}
static HRESULT WINAPI impl_factory(REFCLSID clsid,DWORD flags,LPVOID server,REFIID iid,LPVOID *out) {
    int index=owned(clsid);
    if(index<0) return CoGetClassObject(clsid,flags,server,iid,out);
    if(!out) return E_POINTER;
    *out=NULL;
    if(server) return E_INVALIDARG; /* Owned classes support local in-process activation only. */
    DWORD saved=GetLastError(); ULONG_PTR cookie; HRESULT hr=prepare((unsigned)index,flags,&cookie);
    if(FAILED(hr)) return hr;
    SetLastError(saved); hr=CoGetClassObject(clsid,flags,server,iid,out); saved=GetLastError();
    DeactivateActCtx(0,cookie); SetLastError(saved); return hr;
}
/* Observe the vtable image, not a guessed registry server. A proxy or managed
 * CCW can live in a system module; its image is not the implementation assembly.
 * ReadProcessMemory avoids dereferencing unusual provider results in diagnostics. */
static void trace_module(nb_file_event *event,HRESULT hr,LPVOID *out) {
    if(!event) return;
    LPCWSTR path=NULL; wchar_t buffer[32768];
    void *object=NULL,*vtable=NULL; SIZE_T bytes; HMODULE module=NULL;
    if(SUCCEEDED(hr) && out &&
       ReadProcessMemory(GetCurrentProcess(),out,&object,sizeof(object),&bytes) && bytes==sizeof(object) && object &&
       ReadProcessMemory(GetCurrentProcess(),object,&vtable,sizeof(vtable),&bytes) && bytes==sizeof(vtable) && vtable &&
       GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,(LPCWSTR)vtable,&module)) {
        DWORD n=GetModuleFileNameW(module,buffer,32768);
        if(n && n<32768) path=buffer;
        FreeLibrary(module);
    }
    nb_com_trace_module(event,path);
}
static HRESULT WINAPI hook_create(REFCLSID clsid,LPUNKNOWN outer,DWORD flags,REFIID iid,LPVOID *out) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_com_trace_begin("CoCreateInstance",clsid,iid,flags,owned(clsid)>=0);
    SetLastError(saved); HRESULT hr=impl_create(clsid,outer,flags,iid,out); saved=GetLastError();
    trace_module(event,hr,out);
    nb_file_trace_end(event,SUCCEEDED(hr),(DWORD)hr,saved,2,0); SetLastError(saved); return hr;
}
static HRESULT WINAPI hook_factory(REFCLSID clsid,DWORD flags,LPVOID server,REFIID iid,LPVOID *out) {
    DWORD saved=GetLastError(); nb_file_event *event=nb_com_trace_begin("CoGetClassObject",clsid,iid,flags,owned(clsid)>=0);
    SetLastError(saved); HRESULT hr=impl_factory(clsid,flags,server,iid,out); saved=GetLastError();
    trace_module(event,hr,out);
    nb_file_trace_end(event,SUCCEEDED(hr),(DWORD)hr,saved,2,0); SetLastError(saved); return hr;
}
static nb_binding bindings[]={
    {"CoCreateInstance",L"ole32.dll",hook_create,NULL},
    {"CoGetClassObject",L"ole32.dll",hook_factory,NULL}
};
nb_binding *nb_com_bindings(unsigned *size) { *size=sizeof(bindings)/sizeof(*bindings); return bindings; }
