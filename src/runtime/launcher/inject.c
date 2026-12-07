#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <psapi.h>
#include <stdint.h>
#include "inject.h"
static uintptr_t module_base(DWORD pid,const wchar_t *name) {
    HANDLE snapshot=CreateToolhelp32Snapshot(TH32CS_SNAPMODULE|TH32CS_SNAPMODULE32,pid);
    MODULEENTRY32W m={0}; m.dwSize=sizeof(m); uintptr_t found=0;
    if(snapshot!=INVALID_HANDLE_VALUE && Module32FirstW(snapshot,&m)) do {
        if(!_wcsicmp(m.szModule,name)) { found=(uintptr_t)m.modBaseAddr; break; }
    } while(Module32NextW(snapshot,&m));
    if(snapshot!=INVALID_HANDLE_VALUE) CloseHandle(snapshot);
    if(found) return found;
    /* Before Ldr initialization Toolhelp may have no list. Inspect mapped images
     * instead of assuming system DLLs have identical addresses in both processes. */
    HANDLE process=OpenProcess(PROCESS_QUERY_INFORMATION|PROCESS_VM_READ,FALSE,pid);
    if(!process) return 0;
    MEMORY_BASIC_INFORMATION info; uintptr_t address=0,last=0;
    while(VirtualQueryEx(process,(void*)address,&info,sizeof(info))==sizeof(info)) {
        uintptr_t allocation=(uintptr_t)info.AllocationBase;
        if(info.Type==MEM_IMAGE && allocation!=last) {
            wchar_t path[32768];
            if(GetMappedFileNameW(process,info.AllocationBase,path,32768)) {
                const wchar_t *base=wcsrchr(path,L'\\'); base=base?base+1:path;
                if(!_wcsicmp(base,name)) { found=allocation; break; }
            }
            last=allocation;
        }
        uintptr_t next=(uintptr_t)info.BaseAddress+info.RegionSize;
        if(next<=address) break; address=next;
    }
    CloseHandle(process); return found;
}
static uintptr_t remote_proc(DWORD pid,FARPROC proc) {
    HMODULE own; wchar_t path[32768];
    if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        (LPCWSTR)(uintptr_t)proc,&own) || !GetModuleFileNameW(own,path,32768)) return 0;
    const wchar_t *name=wcsrchr(path,L'\\'); name=name?name+1:path;
    uintptr_t remote=module_base(pid,name);
    return remote?remote+((uintptr_t)proc-(uintptr_t)own):0;
}
static unsigned thread_call(PROCESS_INFORMATION *pi,uintptr_t address,void *argument,DWORD *result) {
    HANDLE thread=CreateRemoteThread(pi->hProcess,NULL,0,(LPTHREAD_START_ROUTINE)address,argument,0,NULL);
    if(!thread) return GetLastError();
    unsigned st=0;
    if(WaitForSingleObject(thread,5000)!=WAIT_OBJECT_0) st=ERROR_TIMEOUT;
    else if(!GetExitCodeThread(thread,result)) st=GetLastError();
    CloseHandle(thread); return st;
}
static unsigned inject(PROCESS_INFORMATION *pi,const wchar_t *dll,const wchar_t *root,int fatal) {
    BOOL self_wow=FALSE,target_wow=FALSE;
    if(!IsWow64Process(GetCurrentProcess(),&self_wow) || !IsWow64Process(pi->hProcess,&target_wow)) return GetLastError();
    if(self_wow!=target_wow) return ERROR_BAD_EXE_FORMAT;
    /* A fresh suspended process may not have kernel32 loaded. A remote thread
     * first completes normal loader initialization, then exits through ntdll.
     * The application entry thread remains suspended. TLS callbacks may run here. */
    uintptr_t bootstrap=remote_proc(pi->dwProcessId,GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"RtlExitUserThread"));
    DWORD bootstrap_result=0;
    if(!bootstrap) return ERROR_PROC_NOT_FOUND;
    unsigned initial=thread_call(pi,bootstrap,NULL,&bootstrap_result);
    if(initial) { if(fatal) { TerminateProcess(pi->hProcess,initial); WaitForSingleObject(pi->hProcess,5000); } return initial; }
    SIZE_T dll_bytes=(wcslen(dll)+1)*sizeof(wchar_t),root_bytes=root?(wcslen(root)+1)*sizeof(wchar_t):0;
    SIZE_T bytes=dll_bytes>root_bytes?dll_bytes:root_bytes;
    void *remote=VirtualAllocEx(pi->hProcess,NULL,bytes,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!remote) return GetLastError();
    unsigned st=0; DWORD result=0;
    if(!WriteProcessMemory(pi->hProcess,remote,dll,dll_bytes,NULL)) st=GetLastError();
    uintptr_t load=remote_proc(pi->dwProcessId,GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"LoadLibraryW"));
    if(!st && !load) st=ERROR_PROC_NOT_FOUND;
    if(!st) st=thread_call(pi,load,remote,&result);
    /* Startup failures terminate the suspended target. A late observer leaves it
     * running and keeps timed-out thread arguments allocated until process exit. */
    if(st && fatal) { TerminateProcess(pi->hProcess,st); WaitForSingleObject(pi->hProcess,5000); }
    if(!root && (fatal || st!=ERROR_TIMEOUT)) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE);
    if(st) { if(root && st!=ERROR_TIMEOUT) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE); return st; }
    const wchar_t *name=wcsrchr(dll,L'\\'); name=name?name+1:dll;
    uintptr_t target=module_base(pi->dwProcessId,name);
    if(!target) { if(root) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE); return ERROR_DLL_INIT_FAILED; }
    HMODULE image=LoadLibraryExW(dll,NULL,DONT_RESOLVE_DLL_REFERENCES);
    if(!image) { unsigned error=GetLastError(); if(root) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE); return error; }
    FARPROC initialize=GetProcAddress(image,root?"NtboxInitializeCapture":"NtboxInitialize");
    if(!initialize) initialize=GetProcAddress(image,root?"NtboxInitializeCapture@4":"NtboxInitialize@4");
    uintptr_t offset=initialize?(uintptr_t)initialize-(uintptr_t)image:0;
    FreeLibrary(image);
    if(!offset) { if(root) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE); return ERROR_PROC_NOT_FOUND; }
    if(root && !WriteProcessMemory(pi->hProcess,remote,root,root_bytes,NULL)) st=GetLastError();
    if(!st) st=thread_call(pi,target+offset,root?remote:NULL,&result);
    if(root && st!=ERROR_TIMEOUT) VirtualFreeEx(pi->hProcess,remote,0,MEM_RELEASE);
    if(st) { if(fatal) { TerminateProcess(pi->hProcess,st); WaitForSingleObject(pi->hProcess,5000); } return st; }
    return result;
}

unsigned nb_inject(PROCESS_INFORMATION *process,const wchar_t *dll) { return inject(process,dll,NULL,1); }
unsigned nb_inject_capture_observer(PROCESS_INFORMATION *process,const wchar_t *dll,const wchar_t *root) { return inject(process,dll,root,0); }
int nb_runtime_loaded(DWORD pid,const wchar_t *dll) {
    const wchar_t *name=wcsrchr(dll,L'\\'); return module_base(pid,name?name+1:dll)!=0;
}
