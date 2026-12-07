#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
static HMODULE self;
__declspec(dllexport) int WINAPI PluginRun(LPCWSTR path,LPCWSTR name,DWORD dynamic) {
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll");
    typedef DWORD (WINAPI *check_fn)(HMODULE);
    check_fn check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule@4");
    if(!check || check(self)) return 90; /* Refuse any write until IAT coverage is verified. */
    HMODULE advapi=GetModuleHandleW(L"advapi32.dll");
    typedef LSTATUS (WINAPI *create_fn)(HKEY,LPCWSTR,DWORD,LPWSTR,DWORD,REGSAM,LPSECURITY_ATTRIBUTES,PHKEY,LPDWORD);
    typedef LSTATUS (WINAPI *set_fn)(HKEY,LPCWSTR,DWORD,DWORD,const BYTE*,DWORD);
    create_fn create=(create_fn)(uintptr_t)GetProcAddress(advapi,"RegCreateKeyExW");
    set_fn set=(set_fn)(uintptr_t)GetProcAddress(advapi,"RegSetValueExW");
    if((void*)create!=(void*)RegCreateKeyExW || (void*)set!=(void*)RegSetValueExW) return 91;
    HKEY key=NULL; DWORD value=0,size=4,type;
    LSTATUS st=dynamic?create(HKEY_CURRENT_USER,path,0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL):
        RegCreateKeyExW(HKEY_CURRENT_USER,path,0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL);
    if(st) return 1;
    st=RegQueryValueExW(key,name,NULL,&type,(BYTE*)&value,&size);
    if(st!=0 && st!=ERROR_FILE_NOT_FOUND) { RegCloseKey(key); return 2; }
    value++;
    st=dynamic?set(key,name,0,REG_DWORD,(BYTE*)&value,4):RegSetValueExW(key,name,0,REG_DWORD,(BYTE*)&value,4);
    if(RegCloseKey(key) || st) return 3;
    return 0;
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
    (void)reserved; if(reason==DLL_PROCESS_ATTACH) self=module; return TRUE;
}
