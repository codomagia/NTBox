#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static DWORD cached,error;
__declspec(dllexport) DWORD WINAPI CachedValue(void) { return error?error:cached; }
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
    (void)module; (void)reserved;
    if(reason!=DLL_PROCESS_ATTACH) return TRUE;
    wchar_t path[512]; char ansi[512]; HKEY key=NULL; DWORD type,size=4,value=0;
    if(!GetEnvironmentVariableW(L"NTBOX_EARLY_TEST_KEY",path,512)) { error=101; return TRUE; }
    error=RegOpenKeyExW(HKEY_CURRENT_USER,path,0,KEY_READ|KEY_WRITE,&key);
    if(error) return TRUE;
    error=RegQueryValueExW(key,L"answer",NULL,&type,(BYTE*)&cached,&size);
    if(!error && (type!=REG_DWORD || cached!=42)) error=102;
    value=43;
    if(!error) error=RegSetValueExW(key,L"earlyW",0,REG_DWORD,(BYTE*)&value,4);
    RegCloseKey(key); if(error) return TRUE;
    if(!WideCharToMultiByte(CP_ACP,0,path,-1,ansi,512,NULL,NULL)) { error=103; return TRUE; }
    error=RegOpenKeyExA(HKEY_CURRENT_USER,ansi,0,KEY_READ|KEY_WRITE,&key);
    if(error) return TRUE;
    size=4; error=RegQueryValueExA(key,"earlyW",NULL,&type,(BYTE*)&value,&size);
    if(!error && value!=43) error=104;
    value=44; if(!error) error=RegSetValueExA(key,"earlyA",0,REG_DWORD,(BYTE*)&value,4);
    RegCloseKey(key);
    /* Unowned system key still comes from Windows during DllMain. */
    if(!error) {
        error=RegOpenKeyExW(HKEY_LOCAL_MACHINE,L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion",0,KEY_READ,&key);
        if(!error) { size=0; error=RegQueryValueExW(key,L"ProductName",NULL,&type,NULL,&size);RegCloseKey(key); }
    }
    return TRUE;
}
