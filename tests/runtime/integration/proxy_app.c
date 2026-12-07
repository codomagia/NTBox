#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>
#include <stdint.h>
#include <sddl.h>
/* Import MSIMG32 statically; the registry access deliberately comes first. */
int wmain(int argc,wchar_t **argv) {
    wchar_t marker[64];
    if(!GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",marker,64)) return 10;
    HKEY key; DWORD value=0,size=sizeof(value),type;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software\\NTBoxProxyFixture",0,KEY_ALL_ACCESS|(sizeof(void*)==8?KEY_WOW64_64KEY:KEY_WOW64_32KEY),&key)) return 11;
    if(RegQueryValueExW(key,L"Value",NULL,&type,(BYTE*)&value,&size) || type!=REG_DWORD || value!=123) return 12;
    if(argc==2 && !wcscmp(argv[1],L"--reopen")) {
        size=sizeof(value);
        if(RegQueryValueExW(key,L"Saved",NULL,&type,(BYTE*)&value,&size) || value!=456) return 13;
    }
    value=456;
    if(RegSetValueExW(key,L"Saved",0,REG_DWORD,(BYTE*)&value,sizeof(value))) return 14;
    RegCloseKey(key);
    if(argc==2 && (!wcscmp(argv[1],L"--spawn") || !wcscmp(argv[1],L"--spawn-as-user") || !wcscmp(argv[1],L"--spawn-low"))) {
        wchar_t exe[32768],cmd[32768];GetModuleFileNameW(NULL,exe,32768);
        if(wcslen(exe)+16>=32768)return 15;
        swprintf(cmd,32768,L"\"%ls\" --child",exe);
        STARTUPINFOEXW si={0};si.StartupInfo.cb=sizeof(si);
        SIZE_T bytes=0;InitializeProcThreadAttributeList(NULL,1,0,&bytes);
        si.lpAttributeList=HeapAlloc(GetProcessHeap(),0,bytes);
        if(!si.lpAttributeList || !InitializeProcThreadAttributeList(si.lpAttributeList,1,0,&bytes))return 16;
        DWORD64 policy=PROCESS_CREATION_MITIGATION_POLICY_DEP_ENABLE;
        if(!UpdateProcThreadAttribute(si.lpAttributeList,0,PROC_THREAD_ATTRIBUTE_MITIGATION_POLICY,&policy,sizeof(policy),NULL,NULL))return 17;
        PROCESS_INFORMATION pi={0};
        if(wcscmp(argv[1],L"--spawn")) {
            HANDLE token=NULL,restricted=NULL;
            if(!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY|TOKEN_DUPLICATE|TOKEN_ASSIGN_PRIMARY|TOKEN_ADJUST_DEFAULT,&token) ||
               !CreateRestrictedToken(token,DISABLE_MAX_PRIVILEGE,0,NULL,0,NULL,0,NULL,&restricted))return 21;
            if(!wcscmp(argv[1],L"--spawn-low")) {
                PSID sid=NULL;
                if(!ConvertStringSidToSidW(L"S-1-16-4096",&sid))return 23;
                TOKEN_MANDATORY_LABEL label={0};label.Label.Sid=sid;label.Label.Attributes=SE_GROUP_INTEGRITY;
                BOOL low=SetTokenInformation(restricted,TokenIntegrityLevel,&label,sizeof(label)+GetLengthSid(sid));
                LocalFree(sid);if(!low)return 24;
            }
            wchar_t env[]=L"NTBOX_SESSION=forged\0NTBOX_PROXY_EXE=forged\0\0";
            BOOL ok=CreateProcessAsUserW(restricted,exe,cmd,NULL,NULL,FALSE,EXTENDED_STARTUPINFO_PRESENT|CREATE_UNICODE_ENVIRONMENT,env,NULL,&si.StartupInfo,&pi);
            CloseHandle(restricted);CloseHandle(token);if(!ok)return 22;
        } else if(!CreateProcessW(exe,cmd,NULL,NULL,FALSE,EXTENDED_STARTUPINFO_PRESENT,NULL,NULL,&si.StartupInfo,&pi))return 18;
        DeleteProcThreadAttributeList(si.lpAttributeList);HeapFree(GetProcessHeap(),0,si.lpAttributeList);
        DWORD code=~0u;
        if(WaitForSingleObject(pi.hProcess,15000)!=WAIT_OBJECT_0 || !GetExitCodeProcess(pi.hProcess,&code))return 19;
        CloseHandle(pi.hThread);CloseHandle(pi.hProcess);if(code)return 20;
    }
    /* Invalid DCs still exercise forwarding to the genuine system implementation. */
    TransparentBlt(NULL,0,0,0,0,NULL,0,0,0,0,0);
    puts("proxy: virtual-registry-before-first-forwarded-call, COW and forwarding passed");
    return 0;
}
