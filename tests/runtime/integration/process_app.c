#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int covered(void) {
    wchar_t marker[64];
    if(!GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",marker,64) || wcscmp(marker,L"registry-iat-v1")) return 0;
    typedef DWORD (WINAPI *check_fn)(HMODULE);
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll");
    check_fn check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule@4");
    return check && !check(GetModuleHandleW(NULL));
}
static int wait_child(PROCESS_INFORMATION *pi) {
    DWORD code=~0u;
    if(WaitForSingleObject(pi->hProcess,10000)==WAIT_OBJECT_0) GetExitCodeProcess(pi->hProcess,&code);
    else TerminateProcess(pi->hProcess,1);
    CloseHandle(pi->hThread); CloseHandle(pi->hProcess); return code?1:0;
}
static int extended_child(LPCWSTR key,int ansi) {
    SECURITY_ATTRIBUTES sa={sizeof(sa),NULL,TRUE};
    HANDLE event=CreateEventW(&sa,TRUE,FALSE,NULL);
    SIZE_T bytes=0; InitializeProcThreadAttributeList(NULL,1,0,&bytes);
    LPPROC_THREAD_ATTRIBUTE_LIST attributes=HeapAlloc(GetProcessHeap(),0,bytes);
    if(!event || !attributes || !InitializeProcThreadAttributeList(attributes,1,0,&bytes) ||
       !UpdateProcThreadAttribute(attributes,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,&event,sizeof(event),NULL,NULL)) return 1;
    PROCESS_INFORMATION pi={0}; BOOL ok;
    wchar_t cmd[2048]; swprintf(cmd,2048,L"test.exe \"%ls\" child %ls %llu",key,ansi?L"extended-a":L"extended-w",(unsigned long long)(uintptr_t)event);
    if(ansi) {
        char narrow[4096];
        if(!WideCharToMultiByte(CP_ACP,0,cmd,-1,narrow,4096,NULL,NULL)) return 2;
        STARTUPINFOEXA si={0};si.StartupInfo.cb=sizeof(si);si.lpAttributeList=attributes;
        ok=CreateProcessA("test.exe",narrow,NULL,NULL,TRUE,EXTENDED_STARTUPINFO_PRESENT,NULL,NULL,&si.StartupInfo,&pi);
    } else {
        STARTUPINFOEXW si={0};si.StartupInfo.cb=sizeof(si);si.lpAttributeList=attributes;
        ok=CreateProcessW(L"test.exe",cmd,NULL,NULL,TRUE,EXTENDED_STARTUPINFO_PRESENT,NULL,NULL,&si.StartupInfo,&pi);
    }
    int failed=!ok || wait_child(&pi) || WaitForSingleObject(event,0)!=WAIT_OBJECT_0;
    DeleteProcThreadAttributeList(attributes);HeapFree(GetProcessHeap(),0,attributes);CloseHandle(event);
    return failed;
}
static int spawn_w(LPCWSTR key,LPCWSTR label,DWORD flags,LPVOID env,int dynamic,PROCESS_INFORMATION *pi) {
    wchar_t self[32768],cmd[32768]; GetModuleFileNameW(NULL,self,32768);
    if(wcslen(self)+wcslen(key)+wcslen(label)+20>=32768) return 1;
    swprintf(cmd,32768,L"\"%ls\" \"%ls\" child %ls",self,key,label);
    STARTUPINFOW si={0}; si.cb=sizeof(si);
    if(dynamic) {
        typedef BOOL (WINAPI *create_fn)(LPCWSTR,LPWSTR,LPSECURITY_ATTRIBUTES,LPSECURITY_ATTRIBUTES,BOOL,DWORD,LPVOID,LPCWSTR,LPSTARTUPINFOW,LPPROCESS_INFORMATION);
        create_fn fn=(create_fn)(uintptr_t)GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"CreateProcessW");
        if((void*)fn!=(void*)CreateProcessW) return 2;
        return fn(self,cmd,NULL,NULL,FALSE,flags,env,NULL,&si,pi)?0:3;
    }
    return CreateProcessW(self,cmd,NULL,NULL,FALSE,flags,env,NULL,&si,pi)?0:3;
}
int wmain(int argc,wchar_t **argv) {
    if(argc<2 || !covered()) return 80;
    HKEY key; DWORD type,size,value=0;
    if(argc>=4 && !wcscmp(argv[2],L"child")) {
        if(argc==5 && !SetEvent((HANDLE)(uintptr_t)_wcstoui64(argv[4],NULL,10))) return 7;
        if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_ALL_ACCESS,&key)) return 1;
        size=4;
        if(RegQueryValueExW(key,L"parent",NULL,&type,(BYTE*)&value,&size) || value!=100) return 2;
        wchar_t custom[128];
        if(!wcscmp(argv[3],L"custom-w") && (!GetEnvironmentVariableW(L"CUSTOM_MARK",custom,128) || wcscmp(custom,L"unicode-значение"))) return 3;
        if(!wcscmp(argv[3],L"ansi") && (!GetEnvironmentVariableW(L"CUSTOM_MARK",custom,128) || wcscmp(custom,L"ansi-value"))) return 4;
        if(!wcscmp(argv[3],L"recursive")) {
            PROCESS_INFORMATION pi={0};
            if(spawn_w(argv[1],L"grandchild",0,NULL,0,&pi) || wait_child(&pi)) return 5;
        }
        value=7;
        if(RegSetValueExW(key,argv[3],0,REG_DWORD,(BYTE*)&value,4) || RegCloseKey(key)) return 6;
        return 0;
    }
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL)) return 10;
    value=100; if(RegSetValueExW(key,L"parent",0,REG_DWORD,(BYTE*)&value,4)) return 11;
    const wchar_t *labels[]={L"plain",L"dynamic",L"suspended",L"custom-w",L"ansi",L"recursive",L"grandchild"};
    for(unsigned i=0;i<7;i++) { LSTATUS st=RegDeleteValueW(key,labels[i]); if(st && st!=ERROR_FILE_NOT_FOUND) return 12; }
    /* Application changes must not replace the already captured NTBox context. */
    SetEnvironmentVariableW(L"NTBOX_SESSION",L"invalid-parent-token");
    SetEnvironmentVariableW(L"NTBOX_PIPE",L"invalid-parent-pipe");
    SetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",L"forged");
    PROCESS_INFORMATION pi={0};
    if(spawn_w(argv[1],L"plain",0,NULL,0,&pi) || wait_child(&pi)) return 13;
    if(spawn_w(argv[1],L"dynamic",0,NULL,1,&pi) || wait_child(&pi)) return 14;
    if(spawn_w(argv[1],L"suspended",CREATE_SUSPENDED,NULL,0,&pi)) return 15;
    size=4;
    if(WaitForSingleObject(pi.hProcess,0)!=WAIT_TIMEOUT ||
       RegQueryValueExW(key,L"suspended",NULL,&type,(BYTE*)&value,&size)!=ERROR_FILE_NOT_FOUND) return 16;
    if(ResumeThread(pi.hThread)!=1 || wait_child(&pi)) return 17;
    wchar_t env[]=L"CUSTOM_MARK=unicode-значение\0NTBOX_SESSION=bad\0NTBOX_PIPE=bad\0NTBOX_BUNDLE_ROOT=bad\0NTBOX_OWNED_FILE=bad\0NTBOX_RUNTIME_ACTIVE=forged\0\0";
    if(spawn_w(argv[1],L"custom-w",CREATE_UNICODE_ENVIRONMENT,env,0,&pi) || wait_child(&pi)) return 18;
    /* Relative ASCII executable name works even when bundle path is Unicode. */
    char cmd[2048],sub[1024];
    if(!WideCharToMultiByte(CP_ACP,0,argv[1],-1,sub,1024,NULL,NULL)) return 19;
    snprintf(cmd,sizeof(cmd),"test.exe \"%s\" child ansi",sub);
    char ansi_env[]="CUSTOM_MARK=ansi-value\0NTBOX_SESSION=bad\0NTBOX_PIPE=bad\0NTBOX_BUNDLE_ROOT=bad\0NTBOX_OWNED_FILE=bad\0NTBOX_RUNTIME_ACTIVE=forged\0\0";
    STARTUPINFOA si={0}; si.cb=sizeof(si);
    if(!CreateProcessA("test.exe",cmd,NULL,NULL,FALSE,0,ansi_env,NULL,&si,&pi) || wait_child(&pi)) return 20;
    if(spawn_w(argv[1],L"recursive",0,NULL,0,&pi) || wait_child(&pi)) return 21;
    if(extended_child(argv[1],0) || extended_child(argv[1],1)) return 30;
    for(unsigned i=0;i<7;i++) { size=4; value=0; if(RegQueryValueExW(key,labels[i],NULL,&type,(BYTE*)&value,&size) || value!=7) return 22; }
    wchar_t still[64];
    if(!GetEnvironmentVariableW(L"NTBOX_PIPE",still,64) || wcscmp(still,L"invalid-parent-pipe")) return 23;
    STARTUPINFOW sw={0}; sw.cb=sizeof(sw); wchar_t other_cmd[]=L"other.exe";
    if(CreateProcessW(L"other.exe",other_cmd,NULL,NULL,FALSE,0,NULL,NULL,&sw,&pi) || GetLastError()!=ERROR_BAD_EXE_FORMAT || pi.hProcess || pi.hThread) return 24;
    wchar_t absent_cmd[]=L"ntbox-missing-child.exe";
    if(CreateProcessW(L"ntbox-missing-child.exe",absent_cmd,NULL,NULL,FALSE,0,NULL,NULL,&sw,&pi) || GetLastError()!=ERROR_FILE_NOT_FOUND) return 25;
    wchar_t unsupported_cmd[]=L"test.exe";
    if(CreateProcessW(L"test.exe",unsupported_cmd,NULL,NULL,FALSE,DEBUG_PROCESS,NULL,NULL,&sw,&pi) || GetLastError()!=ERROR_NOT_SUPPORTED) return 26;
    RegCloseKey(key);
    FILE *f=_wfopen(L"process-result.txt",L"w"); if(!f) return 27;
    fputs("children=7 cross-architecture=rejected suspended=preserved environment=preserved\n",f); fclose(f);
    return 0;
}
