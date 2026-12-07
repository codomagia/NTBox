#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdint.h>
#include <string.h>
#include "hooks.h"
#include "file_bridge.h"
#include "module_retry.h"

static HMODULE runtime_module;
static wchar_t bundle_root[32768];
static SRWLOCK patch_lock=SRWLOCK_INIT;
static nb_binding *registry;
static unsigned registry_count;
static nb_binding *ansi_registry;
static unsigned ansi_registry_count;
static nb_binding *registry_providers;
static unsigned registry_provider_count;
static nb_binding *native;
static unsigned native_count;
static nb_binding *process;
static unsigned process_count;
static nb_binding *files;
static unsigned file_count;
static nb_binding *ansi_files,*native_files;
static unsigned ansi_file_count,native_file_count;
static nb_binding *com;
static unsigned com_count;
static nb_binding *shell;
static unsigned shell_count;
static unsigned patch_all(void);
static HMODULE WINAPI hook_load_w(LPCWSTR name);
static HMODULE WINAPI hook_load_a(LPCSTR name);
static HMODULE WINAPI hook_load_ex_w(LPCWSTR name,HANDLE file,DWORD flags);
static HMODULE WINAPI hook_load_ex_a(LPCSTR name,HANDLE file,DWORD flags);
static FARPROC WINAPI hook_get_proc(HMODULE module,LPCSTR name);
static nb_binding loader[]={
    {"LoadLibraryW",L"kernel32.dll",hook_load_w,NULL},
    {"LoadLibraryA",L"kernel32.dll",hook_load_a,NULL},
    {"LoadLibraryExW",L"kernel32.dll",hook_load_ex_w,NULL},
    {"LoadLibraryExA",L"kernel32.dll",hook_load_ex_a,NULL},
    {"GetProcAddress",L"kernel32.dll",hook_get_proc,NULL}
};
static nb_binding *binding_for(const char *name,void *address) {
    for(unsigned i=0;i<registry_provider_count;i++)
        if(!strcmp(name,registry_providers[i].name) &&
           (address==(void*)registry_providers[i].original || address==registry_providers[i].hook)) return &registry_providers[i];
    for(unsigned i=0;i<registry_count;i++) if(!strcmp(name,registry[i].name)) return &registry[i];
    for(unsigned i=0;i<ansi_registry_count;i++) if(!strcmp(name,ansi_registry[i].name)) return &ansi_registry[i];
    for(unsigned i=0;i<native_count;i++) if(!strcmp(name,native[i].name)) return &native[i];
    for(unsigned i=0;i<process_count;i++) if(!strcmp(name,process[i].name)) return &process[i];
    for(unsigned i=0;i<file_count;i++) if(!strcmp(name,files[i].name)) return &files[i];
    for(unsigned i=0;i<ansi_file_count;i++) if(!strcmp(name,ansi_files[i].name)) return &ansi_files[i];
    for(unsigned i=0;i<native_file_count;i++) if(!strcmp(name,native_files[i].name)) return &native_files[i];
    for(unsigned i=0;i<com_count;i++) if(!strcmp(name,com[i].name)) return &com[i];
    for(unsigned i=0;i<shell_count;i++) if(!strcmp(name,shell[i].name)) return &shell[i];
    for(unsigned i=0;i<sizeof(loader)/sizeof(*loader);i++) if(!strcmp(name,loader[i].name)) return &loader[i];
    return NULL;
}
static int app_module(HMODULE module) {
    if(module==runtime_module || ((uintptr_t)module&3)) return 0;
    if(module==GetModuleHandleW(NULL)) return 1;
    wchar_t path[32768];
    DWORD n=GetModuleFileNameW(module,path,32768);
    size_t prefix=wcslen(bundle_root);
    if(!n || n>=32768) return 0;
    if(!_wcsnicmp(path,bundle_root,prefix) && path[prefix]=='\\') return 1;
    /* Capture must also observe installed/shared application DLLs. Portable
     * still patches only bundle modules. Windows DLLs remain unmodified. */
    if(nb_capture) {
        wchar_t windows[32768]; DWORD size=GetWindowsDirectoryW(windows,32768);
        if(!size || size>=32768) return 0;
        return _wcsnicmp(path,windows,size) || (path[size] && path[size]!='\\');
    }
    return 0;
}
/* No loader APIs while patch_lock is held: pins are acquired first. This avoids
 * inversion with another thread's LoadLibrary/DllMain -> patch_all path. */
static unsigned inspect(HMODULE module,int check_only,unsigned *matched) {
    BYTE *base=(BYTE*)module;
    IMAGE_DOS_HEADER *dos=(IMAGE_DOS_HEADER*)base;
    if(dos->e_magic!=IMAGE_DOS_SIGNATURE) return ERROR_BAD_EXE_FORMAT;
    IMAGE_NT_HEADERS *nt=(IMAGE_NT_HEADERS*)(base+dos->e_lfanew);
    if(nt->Signature!=IMAGE_NT_SIGNATURE) return ERROR_BAD_EXE_FORMAT;
    DWORD rva=nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
    if(!rva) return 0;
    for(IMAGE_IMPORT_DESCRIPTOR *d=(IMAGE_IMPORT_DESCRIPTOR*)(base+rva);d->Name;d++) {
        if(!d->OriginalFirstThunk) continue;
        IMAGE_THUNK_DATA *names=(IMAGE_THUNK_DATA*)(base+d->OriginalFirstThunk),*slots=(IMAGE_THUNK_DATA*)(base+d->FirstThunk);
        for(;names->u1.AddressOfData;names++,slots++) {
            if(IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
            const char *name=(const char*)((IMAGE_IMPORT_BY_NAME*)(base+names->u1.AddressOfData))->Name;
            nb_binding *b=binding_for(name,(void*)(uintptr_t)slots->u1.Function);
            if(!b || !b->original) continue;
            void *current=(void*)(uintptr_t)slots->u1.Function;
            if(current==b->hook) { (*matched)++; continue; }
            /* Name alone is insufficient: do not replace unrelated exports. */
            if(current!=(void*)b->original) continue;
            if(check_only) return ERROR_INVALID_FUNCTION;
            DWORD old;
            if(!VirtualProtect(&slots->u1.Function,sizeof(ULONG_PTR),PAGE_READWRITE,&old)) return GetLastError();
            InterlockedExchangePointer((PVOID volatile*)&slots->u1.Function,b->hook);
            if(!VirtualProtect(&slots->u1.Function,sizeof(ULONG_PTR),old,&old)) return GetLastError();
            (*matched)++;
        }
    }
    return 0;
}
static unsigned patch_once(void) {
    HANDLE snapshot=CreateToolhelp32Snapshot(TH32CS_SNAPMODULE,GetCurrentProcessId());
    if(snapshot==INVALID_HANDLE_VALUE) return GetLastError();
    MODULEENTRY32W m={0}; m.dwSize=sizeof(m); unsigned st=0;
    if(!Module32FirstW(snapshot,&m)) st=GetLastError();
    else do {
        HMODULE pin=NULL;
        /* GetModuleHandleEx pins this particular mapping during inspection. */
        if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,(LPCWSTR)m.modBaseAddr,&pin)) continue;
        if(app_module(pin)) {
            unsigned matched=0;
            AcquireSRWLockExclusive(&patch_lock); st=inspect(pin,0,&matched); ReleaseSRWLockExclusive(&patch_lock);
        }
        FreeLibrary(pin);
        if(st) break;
    } while(Module32NextW(snapshot,&m));
    if(!st) {DWORD error=GetLastError();if(error!=ERROR_NO_MORE_FILES)st=error;}
    CloseHandle(snapshot); return st;
}
static unsigned patch_all(void) {return nb_retry_modules(patch_once);}
unsigned nb_modules_patch(void) { return patch_all(); }
static HMODULE after_load(HMODULE module,DWORD flags) {
    DWORD error=GetLastError();
    if(module && !(flags&(LOAD_LIBRARY_AS_DATAFILE|LOAD_LIBRARY_AS_DATAFILE_EXCLUSIVE|LOAD_LIBRARY_AS_IMAGE_RESOURCE|DONT_RESOLVE_DLL_REFERENCES))) {
        unsigned st=patch_all();
        if(st) { FreeLibrary(module); SetLastError(st); return NULL; }
    }
    SetLastError(error); return module;
}
static HMODULE WINAPI hook_load_w(LPCWSTR name) { return after_load(LoadLibraryW(name),0); }
static HMODULE WINAPI hook_load_a(LPCSTR name) { return after_load(LoadLibraryA(name),0); }
static HMODULE WINAPI hook_load_ex_w(LPCWSTR name,HANDLE file,DWORD flags) { return after_load(LoadLibraryExW(name,file,flags),flags); }
static HMODULE WINAPI hook_load_ex_a(LPCSTR name,HANDLE file,DWORD flags) { return after_load(LoadLibraryExA(name,file,flags),flags); }
static FARPROC WINAPI hook_get_proc(HMODULE module,LPCSTR name) {
    FARPROC original=GetProcAddress(module,name); DWORD error=GetLastError();
    if(original && (uintptr_t)name>0xffff) {
        nb_binding *b=binding_for(name,(void*)original);
        if(b && original==b->original) original=(FARPROC)b->hook;
    }
    SetLastError(error); return original;
}
/* Diagnostic for controlled fixtures: no mutation, no execution of client code. */
__declspec(dllexport) DWORD WINAPI NtboxCheckModule(HMODULE module) {
    HMODULE pin=NULL; unsigned matched=0;
    if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,(LPCWSTR)module,&pin)) return GetLastError();
    unsigned st=ERROR_INVALID_PARAMETER;
    if(app_module(pin)) {
        AcquireSRWLockExclusive(&patch_lock); st=inspect(pin,1,&matched); ReleaseSRWLockExclusive(&patch_lock);
        if(!st && !matched) st=ERROR_PROC_NOT_FOUND;
    }
    FreeLibrary(pin); return st;
}
unsigned nb_modules_initialize(void) {
    DWORD n=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",bundle_root,32768);
    if(!n || n>=32768) return ERROR_INVALID_PARAMETER;
    while(n && bundle_root[n-1]=='\\') bundle_root[--n]=0;
    if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        (LPCWSTR)(uintptr_t)nb_modules_initialize,&runtime_module)) return GetLastError();
    registry=nb_registry_bindings(&registry_count);
    ansi_registry=nb_ansi_registry_bindings(&ansi_registry_count);
    native=nb_native_bindings(&native_count);
    process=nb_process_bindings(&process_count);
    files=nb_file_bindings(&file_count);
    ansi_files=nb_ansi_file_bindings(&ansi_file_count);
    native_files=nb_native_file_bindings(&native_file_count);
    com=nb_com_bindings(&com_count);
    shell=nb_shell_bindings(&shell_count);
    nb_binding *tables[]={registry,ansi_registry,native,process,files,ansi_files,native_files,com,shell,loader};
    unsigned counts[]={registry_count,ansi_registry_count,native_count,process_count,file_count,ansi_file_count,native_file_count,com_count,shell_count,sizeof(loader)/sizeof(*loader)};
    for(unsigned group=0;group<sizeof(tables)/sizeof(*tables);group++) {
        nb_binding *table=tables[group]; unsigned count=counts[group];
        for(unsigned i=0;i<count;i++) {
            HMODULE provider=GetModuleHandleW(table[i].provider);
            if(!provider || !(table[i].original=GetProcAddress(provider,table[i].name))) return ERROR_PROC_NOT_FOUND;
        }
    }
    unsigned st=nb_registry_providers_initialize(); if(st) return st;
    registry_providers=nb_registry_provider_bindings(&registry_provider_count);
    return patch_all();
}
