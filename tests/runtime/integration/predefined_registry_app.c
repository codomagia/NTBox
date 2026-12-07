#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
int wmain(int argc,wchar_t **argv) {
    if(argc!=2)return 1;
    HKEY roots[]={HKEY_CURRENT_USER,HKEY_LOCAL_MACHINE,HKEY_CLASSES_ROOT};
    for(unsigned i=0;i<3;i++) {
        HKEY alias=(HKEY)(uintptr_t)(uint32_t)(uintptr_t)roots[i],h=NULL;
        DWORD value=0,size=4,type=0;
        /* Query first: an old runtime fails before any potentially host write. */
        if(RegGetValueW(alias,argv[1],L"seed",RRF_RT_REG_DWORD,&type,&value,&size) || value!=42)return 10+(int)i;
        if(RegOpenKeyExW(alias,argv[1],0,KEY_READ,&h))return 20+(int)i;
        if(RegCloseKey(h))return 23;
        char ansi[512];if(!WideCharToMultiByte(CP_ACP,0,argv[1],-1,ansi,512,NULL,NULL))return 24;
        if(RegOpenKeyExA(alias,ansi,0,KEY_READ,&h) || RegCloseKey(h))return 25;
        wchar_t child[512];swprintf(child,512,L"%ls\\created",argv[1]);
        if(RegCreateKeyExW(alias,child,0,NULL,0,KEY_ALL_ACCESS,NULL,&h,NULL))return 30+(int)i;
        value=77;
        if(RegSetValueExW(h,L"value",0,REG_DWORD,(BYTE*)&value,4) || RegCloseKey(h))return 33;
        value=0;size=4;
        if(RegGetValueW(roots[i],child,L"value",RRF_RT_REG_DWORD,&type,&value,&size) || value!=77)return 34;
        REGSAM other=sizeof(void*)==8?KEY_WOW64_32KEY:KEY_WOW64_64KEY;
        if(RegOpenKeyExW(alias,child,0,KEY_READ|other,&h)!=ERROR_FILE_NOT_FOUND)return 35;
#ifdef _WIN64
        /* Matching low bits alone must not turn an arbitrary handle into HKCU. */
        HKEY unrelated=(HKEY)(uintptr_t)(UINT64_C(0x1234567800000000)|(uint32_t)(uintptr_t)roots[i]);
        if(RegOpenKeyExW(unrelated,argv[1],0,KEY_READ,&h)==ERROR_SUCCESS)return 36;
#endif
    }
    puts("PREDEFINED ALIASES PASS");return 0;
}
