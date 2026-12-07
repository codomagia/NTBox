
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <dwrite.h>
#include <stdio.h>
#include <string.h>
int wmain(int argc,wchar_t **argv) {
    int child=argc==2 && !wcscmp(argv[1],L"--child");
    int reopen=argc==2 && !wcscmp(argv[1],L"--reopen");
    if(!!GetModuleHandleW(L"ntbox_runtime.dll")!=child)return 10;
    const GUID unknown={0,0,0,{0xc0,0,0,0,0,0,0,0x46}};IUnknown *factory=NULL;
    HRESULT hr=DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED,&unknown,&factory);
    if(FAILED(hr) || !factory)return 11;IUnknown_Release(factory);
    if(!GetModuleHandleW(L"ntbox_runtime.dll"))return 12;
    HKEY key;DWORD value=0,size=4,type=0;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,L"Software\\NTBoxProxyFixture",0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL))return 13;
    if(child || reopen) {
        if(RegQueryValueExW(key,L"saved",NULL,&type,(BYTE*)&value,&size) || value!=456)return 14;
    }
    value=456;if(RegSetValueExW(key,child?L"child":L"saved",0,REG_DWORD,(BYTE*)&value,4))return 15;
    if(!child && !reopen) {
        wchar_t self[32768],command[32768];GetModuleFileNameW(NULL,self,32768);
        swprintf(command,32768,L"\"%ls\" --child",self);STARTUPINFOW startup={0};startup.cb=sizeof(startup);PROCESS_INFORMATION pi={0};
        if(!CreateProcessW(self,command,NULL,NULL,FALSE,0,NULL,NULL,&startup,&pi))return 16;
        DWORD code=99;if(WaitForSingleObject(pi.hProcess,15000)==WAIT_OBJECT_0)GetExitCodeProcess(pi.hProcess,&code);else TerminateProcess(pi.hProcess,99);
        CloseHandle(pi.hThread);CloseHandle(pi.hProcess);if(code)return 17;
        value=0;size=4;if(RegQueryValueExW(key,L"child",NULL,&type,(BYTE*)&value,&size) || value!=456)return 18;
    }
    RegCloseKey(key);puts("EXPORT PROXY PASS: first-call bootstrap, shared ordinary child, persisted registry");return 0;
}
