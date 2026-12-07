
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int child(int argc,wchar_t **argv) {
    if(argc!=7)return 20;
    int box=_wtoi(argv[3]),prefer=_wtoi(argv[4]),signature=_wtoi(argv[5]),ordinary=_wtoi(argv[6]);
    if(!!GetModuleHandleW(L"ntbox_runtime.dll")!=box)return 21;
    DWORD value=0;
    if(!GetProcessMitigationPolicy(GetCurrentProcess(),ProcessImageLoadPolicy,&value,4) || !!(value&4)!=prefer)return 22;
    if(!GetProcessMitigationPolicy(GetCurrentProcess(),ProcessSignaturePolicy,&value,4) || !!(value&1)!=signature)return 23;
    if(ordinary && box) {
        HKEY key;DWORD type=0,size=4;value=0;
        if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_ALL_ACCESS,&key) || RegQueryValueExW(key,L"parent",NULL,&type,(BYTE*)&value,&size) || value!=123)return 24;
        value=456;if(RegSetValueExW(key,L"parent",0,REG_DWORD,(BYTE*)&value,4))return 25;RegCloseKey(key);
    }
    return 0;
}
static int spawn(LPCWSTR key,HANDLE token,unsigned bytes,unsigned choice,int mutate,int box,int prefer,int ordinary) {
    SIZE_T length=0;InitializeProcThreadAttributeList(NULL,1,0,&length);
    LPPROC_THREAD_ATTRIBUTE_LIST attributes=calloc(1,length);
    if(!attributes || !InitializeProcThreadAttributeList(attributes,1,0,&length))return 30;
    int signature=token && bytes>=8;
    ULONGLONG policy[2]={(signature?(1ull<<44):0)|((ULONGLONG)choice<<60),0},original[2];memcpy(original,policy,sizeof(policy));
    if(!UpdateProcThreadAttribute(attributes,0,PROC_THREAD_ATTRIBUTE_MITIGATION_POLICY,policy,bytes,NULL,NULL))return 31;
    if(memcmp(original,policy,sizeof(policy)))return 32;
    /* Native Update retains a pointer, so changes made BEFORE creation must be
     * reflected. The adapter must refresh its own shadow value, not freeze it. */
    if(mutate && bytes>=8) {choice=choice==2?0:2;policy[0]=(policy[0]&~(3ull<<60))|((ULONGLONG)choice<<60);}
    int expected=bytes==4?prefer:(choice==2?0:(choice==1 || prefer));
    wchar_t self[32768],command[32768];GetModuleFileNameW(NULL,self,32768);
    if(wcslen(self)+wcslen(key)+100>=32768)return 33;
    swprintf(command,32768,L"\"%ls\" \"%ls\" child %d %d %d %d",self,key,box,expected,signature,ordinary);
    STARTUPINFOEXW startup={0};startup.StartupInfo.cb=sizeof(startup);startup.lpAttributeList=attributes;PROCESS_INFORMATION pi={0};
    DWORD flags=EXTENDED_STARTUPINFO_PRESENT|CREATE_SUSPENDED;
    BOOL ok=token?CreateProcessAsUserW(token,self,command,NULL,NULL,FALSE,flags,NULL,NULL,&startup.StartupInfo,&pi):
        CreateProcessW(self,command,NULL,NULL,FALSE,flags,NULL,NULL,&startup.StartupInfo,&pi);
    DWORD error=GetLastError();DeleteProcThreadAttributeList(attributes);free(attributes);
    if(!ok){fprintf(stderr,"CreateProcess failed %lu\n",error);return 34;}
    if(WaitForSingleObject(pi.hProcess,0)!=WAIT_TIMEOUT || ResumeThread(pi.hThread)!=1)return 35;
    DWORD code=99;if(WaitForSingleObject(pi.hProcess,10000)==WAIT_OBJECT_0)GetExitCodeProcess(pi.hProcess,&code);else TerminateProcess(pi.hProcess,99);
    CloseHandle(pi.hThread);CloseHandle(pi.hProcess);
    if(code)fprintf(stderr,"child bytes=%u choice=%u mutate=%d box=%d prefer=%d code=%lu\n",bytes,choice,mutate,box,prefer,code);
    return (int)code;
}
int wmain(int argc,wchar_t **argv) {
    if(argc>=3 && !wcscmp(argv[2],L"child"))return child(argc,argv);
    if(argc!=5 || !GetModuleHandleW(L"ntbox_runtime.dll"))return 1;
    int host=_wtoi(argv[2]),prefer=_wtoi(argv[3]),none=_wtoi(argv[4]);
    HKEY key;DWORD value=123,type=0,size=4;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL) || RegSetValueExW(key,L"parent",0,REG_DWORD,(BYTE*)&value,4))return 2;
    int status=spawn(argv[1],NULL,8,0,0,!none,prefer,1);if(status)return status;
    if(RegQueryValueExW(key,L"parent",NULL,&type,(BYTE*)&value,&size) || value!=(none?123:456))return 3;RegCloseKey(key);
    HANDLE current=NULL,restricted=NULL;BYTE user[1024],world[SECURITY_MAX_SID_SIZE];DWORD length=0,world_length=sizeof(world);
    if(!OpenProcessToken(GetCurrentProcess(),TOKEN_ALL_ACCESS,&current) || !GetTokenInformation(current,TokenUser,user,sizeof(user),&length) || !CreateWellKnownSid(WinWorldSid,NULL,world,&world_length))return 4;
    SID_AND_ATTRIBUTES restricting[2]={{((TOKEN_USER*)user)->User.Sid,0},{world,0}};
    if(!CreateRestrictedToken(current,DISABLE_MAX_PRIVILEGE|WRITE_RESTRICTED,0,NULL,0,NULL,2,restricting,&restricted) || !IsTokenRestricted(restricted))return 5;
    if(!host) {
        /* Default remains fail-closed: it must attempt injection, and Windows
         * rejects our unsigned runtime under the caller's CIG policy. */
        status=spawn(argv[1],restricted,8,0,0,1,prefer,0);
        CloseHandle(restricted);CloseHandle(current);
        if(status!=34)return 6;
        puts("PROCESS POLICY PASS: ordinary COW; protected injection rejected rather than silently skipped");return 0;
    }
    for(unsigned bytes=4;bytes<=16;bytes*=2)for(unsigned choice=0;choice<3;choice++)for(int mutate=0;mutate<2;mutate++) {
        status=spawn(argv[1],restricted,bytes,choice,mutate,!host,prefer,0);if(status)return status;
    }
    CloseHandle(restricted);CloseHandle(current);puts("PROCESS POLICY PASS: ordinary COW +18 restricted children, mutable mitigation vectors, suspended preserved");return 0;
}
