#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "nt_types.h"

static const GUID local_class={0xb1b2586d,0x9d61,0x49cd,{0x8e,0x22,0x6e,0xf8,0xd0,0x55,0xa4,0x09}};
static const GUID git_class={0x00000323,0,0,{0xc0,0,0,0,0,0,0,0x46}};
static int marker(void) {
    wchar_t mode[32];
    return GetEnvironmentVariableW(L"NTBOX_MODE",mode,32) && !wcscmp(mode,L"capture");
}
int wmain(int argc,wchar_t **argv) {
    if(argc==4 && !wcscmp(argv[3],L"observer")) {
        /* Synchronize the fixture with late attachment, without a context-bearing environment. */
        DWORD deadline=GetTickCount()+8000;
        while(!marker() && GetTickCount()<deadline) Sleep(20);
    }
    if(argc<3 || !marker()) return 80;
    HKEY key; DWORD type,bytes,value;
    if(argc==4) {
        if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_READ|KEY_WRITE,&key)) return 1;
        bytes=4;
        if(RegQueryValueExW(key,L"parent",NULL,&type,(BYTE*)&value,&bytes) || value!=42) return 2;
        value=43;
        if(RegSetValueExW(key,!wcscmp(argv[3],L"observer")?L"observer":L"child",0,REG_DWORD,(BYTE*)&value,4) || RegCloseKey(key)) return 3;
        return 0;
    }
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL)) return 10;
    value=42;
    if(RegSetValueExW(key,L"parent",0,REG_DWORD,(BYTE*)&value,4)) return 11;
    if(RegSetValueExA(key,"ansi",0,REG_SZ,(const BYTE*)"host-value",11)) return 12;
    char data[32]={0}; bytes=sizeof(data);
    if(RegQueryValueExA(key,"ansi",NULL,&type,(BYTE*)data,&bytes) || strcmp(data,"host-value")) return 13;
    /* The virtual broker's 4096-byte data limit must not affect host capture. */
    BYTE large[8192]; memset(large,0x5a,sizeof(large));
    if(RegSetValueExW(key,L"large",0,REG_BINARY,large,sizeof(large))) return 14;
    typedef nb_status (NTAPI *open_fn)(PHANDLE,ACCESS_MASK,nb_attributes*);
    typedef nb_status (NTAPI *query_fn)(HANDLE,nb_unicode*,ULONG,PVOID,ULONG,PULONG);
    typedef nb_status (NTAPI *close_fn)(HANDLE);
    HMODULE nt=GetModuleHandleW(L"ntdll.dll");
    open_fn open=(open_fn)(uintptr_t)GetProcAddress(nt,"NtOpenKey");
    query_fn query=(query_fn)(uintptr_t)GetProcAddress(nt,"NtQueryValueKey");
    close_fn close=(close_fn)(uintptr_t)GetProcAddress(nt,"NtClose");
    wchar_t empty[]=L"",name[]=L"large";
    nb_unicode sub={0,2,empty},val={10,12,name};
    nb_attributes attrs={sizeof(attrs),key,&sub,0x40,NULL,NULL}; HANDLE handle;
    if(open(&handle,KEY_READ,&attrs)<0) return 15;
    BYTE out[8204]; ULONG needed=0;
    if(query(handle,&val,2,out,sizeof(out),&needed)<0 || needed!=sizeof(out) || out[12]!=0x5a || close(handle)<0) return 16;
    if(RegCloseKey(key)) return 17;
    wchar_t external[32768];
    if(wcslen(argv[2])+32>=32768) return 37;
    wcscpy(external,argv[2]); wchar_t *last=wcsrchr(external,L'\\'); if(!last) return 38;
    wcscpy(last+1,L"external.dll");
    HMODULE library=LoadLibraryW(external); if(!library) return 39;
    typedef int (WINAPI *plugin_fn)(LPCWSTR,LPCWSTR,DWORD);
    plugin_fn plugin=(plugin_fn)(uintptr_t)GetProcAddress(library,"PluginRun");
    if(!plugin) plugin=(plugin_fn)(uintptr_t)GetProcAddress(library,"PluginRun@12");
    int plugin_status=plugin?plugin(argv[1],L"external",1):40;
    FreeLibrary(library); if(plugin_status) return plugin_status;
    /* Configured redirects must not change which physical file is read. */
    HANDLE file=CreateFileW(argv[2],GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    if(file==INVALID_HANDLE_VALUE || !ReadFile(file,data,4,&bytes,NULL) || bytes!=4 || memcmp(data,"HOST",4)) return 18;
    CloseHandle(file);
    char ansi_path[32768];
    if(!WideCharToMultiByte(CP_ACP,0,argv[2],-1,ansi_path,sizeof(ansi_path),NULL,NULL)) return 28;
    file=CreateFileA(ansi_path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    if(file==INVALID_HANDLE_VALUE || !ReadFile(file,data,4,&bytes,NULL) || memcmp(data,"HOST",4)) return 29;
    CloseHandle(file);
    wchar_t native_path[32768];
    if(wcslen(argv[2])+5>=32768) return 30;
    wcscpy(native_path,L"\\??\\"); wcscat(native_path,argv[2]);
    nb_unicode filename={(USHORT)(wcslen(native_path)*2),(USHORT)((wcslen(native_path)+1)*2),native_path};
    nb_attributes file_attrs={sizeof(file_attrs),NULL,&filename,0x40,NULL,NULL}; nb_io_status io;
    nb_nt_open_file_fn open_file=(nb_nt_open_file_fn)(uintptr_t)GetProcAddress(nt,"NtOpenFile");
    if(open_file(&file,GENERIC_READ|SYNCHRONIZE,&file_attrs,&io,FILE_SHARE_READ,0x20)<0) return 31;
    if(!ReadFile(file,data,4,&bytes,NULL) || memcmp(data,"HOST",4) || close(file)<0) return 32;
    file=CreateFileW(argv[2],GENERIC_WRITE,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    if(file==INVALID_HANDLE_VALUE || !WriteFile(file,"SEEN",4,&bytes,NULL)) return 19;
    CloseHandle(file);
    if(FAILED(CoInitializeEx(NULL,COINIT_APARTMENTTHREADED))) return 20;
    IUnknown *object=NULL;
    HRESULT hr=CoCreateInstance(&local_class,NULL,CLSCTX_INPROC_SERVER,&IID_IUnknown,(void**)&object);
    if(hr!=REGDB_E_CLASSNOTREG) return 21;
    hr=CoGetClassObject(&local_class,CLSCTX_INPROC_SERVER,NULL,&IID_IClassFactory,(void**)&object);
    if(hr!=REGDB_E_CLASSNOTREG) return 22;
    if(FAILED(CoCreateInstance(&git_class,NULL,CLSCTX_INPROC_SERVER,&IID_IUnknown,(void**)&object))) return 23;
    object->lpVtbl->Release(object); CoUninitialize();
    wchar_t self[32768],command[32768]; GetModuleFileNameW(NULL,self,32768);
    if(wcslen(self)+wcslen(argv[1])+wcslen(argv[2])+20>=32768) return 24;
    swprintf(command,32768,L"\"%ls\" \"%ls\" \"%ls\" child",self,argv[1],argv[2]);
    wchar_t env[]=L"NTBOX_MODE=portable\0NTBOX_BUNDLE_ROOT=C:\\invalid\0NTBOX_SESSION=bad\0NTBOX_PIPE=bad\0";
    STARTUPINFOW si={0}; si.cb=sizeof(si); PROCESS_INFORMATION pi={0};
    if(!CreateProcessW(self,command,NULL,NULL,FALSE,CREATE_UNICODE_ENVIRONMENT,env,NULL,&si,&pi)) return 25;
    DWORD code=~0u;
    if(WaitForSingleObject(pi.hProcess,10000)==WAIT_OBJECT_0) GetExitCodeProcess(pi.hProcess,&code);
    else TerminateProcess(pi.hProcess,26);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    if(code) return 27;
    /* Bypass our GetProcAddress/CreateProcess hooks through the loader export.
     * This models a launcher with its own process creation implementation. */
    typedef struct { USHORT length,maximum; char *buffer; } ansi_name;
    typedef LONG (NTAPI *ldr_fn)(HMODULE,ansi_name*,ULONG,PVOID*);
    typedef BOOL (WINAPI *create_fn)(LPCWSTR,LPWSTR,LPSECURITY_ATTRIBUTES,LPSECURITY_ATTRIBUTES,BOOL,DWORD,LPVOID,LPCWSTR,LPSTARTUPINFOW,LPPROCESS_INFORMATION);
    ldr_fn lookup=(ldr_fn)(uintptr_t)GetProcAddress(nt,"LdrGetProcedureAddress");
    char function[]="CreateProcessW"; ansi_name export_name={sizeof(function)-1,sizeof(function),function}; create_fn direct=NULL;
    if(!lookup || lookup(GetModuleHandleW(L"kernel32.dll"),&export_name,0,(PVOID*)&direct)<0 || !direct || direct==CreateProcessW) return 33;
    swprintf(command,32768,L"\"%ls\" \"%ls\" \"%ls\" observer",self,argv[1],argv[2]);
    wchar_t clean_env[]=L"NTBOX_OBSERVER_FIXTURE=1\0";
    if(!direct(self,command,NULL,NULL,FALSE,CREATE_UNICODE_ENVIRONMENT,clean_env,NULL,&si,&pi)) return 34;
    code=~0u;
    if(WaitForSingleObject(pi.hProcess,12000)==WAIT_OBJECT_0) GetExitCodeProcess(pi.hProcess,&code);
    else TerminateProcess(pi.hProcess,35);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    return code?36:0;
}
