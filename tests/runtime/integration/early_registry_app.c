#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef LONG (NTAPI *lookup_fn)(HMODULE,void*,USHORT,void**);
typedef struct { USHORT length,capacity; char *buffer; } ansi_name;
int wmain(int argc,wchar_t **argv) {
    if(argc!=3) return 80;
    /* An untracked real HKCU parent must still route its owned child locally. */
    HKEY current=NULL,duplicate=NULL,child=NULL;
    if(RegOpenCurrentUser(KEY_ALL_ACCESS,&current) ||
       !DuplicateHandle(GetCurrentProcess(),current,GetCurrentProcess(),(PHANDLE)&duplicate,0,FALSE,DUPLICATE_SAME_ACCESS)) return 81;
    RegCloseKey(current);
    if(RegCreateKeyExW(duplicate,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL)) return 82;
    DWORD duplicated=51;
    if(RegSetValueExW(child,L"duplicated-parent",0,REG_DWORD,(BYTE*)&duplicated,4) || RegCloseKey(child)) return 83;
    RegCloseKey(duplicate);
    HKEY key;DWORD answer=42;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL) ||
       RegSetValueExW(key,L"answer",0,REG_DWORD,(BYTE*)&answer,4) || RegCloseKey(key)) return 1;
    SetEnvironmentVariableW(L"NTBOX_EARLY_TEST_KEY",argv[1]);
    /* Bypass NTBox's LoadLibrary/GetProcAddress IAT adapters, as system loaders do. */
    lookup_fn lookup=(lookup_fn)(uintptr_t)GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"LdrGetProcedureAddress");
    HMODULE (WINAPI *load)(LPCWSTR)=NULL;
    ansi_name name={12,13,"LoadLibraryW"};
    if(!lookup || lookup(GetModuleHandleW(L"kernel32.dll"),&name,0,(void**)&load)<0 || !load) return 2;
    for(unsigned i=0;i<3;i++) {
        HMODULE module=load(argv[2]); if(!module) return 3;
        DWORD (WINAPI *cached)(void)=NULL;
        name.length=11;name.capacity=12;name.buffer="CachedValue";
        if(lookup(module,&name,0,(void**)&cached)<0) {
            name.length=13;name.capacity=14;name.buffer="CachedValue@0";
            lookup(module,&name,0,(void**)&cached);
        }
        DWORD result=cached?cached():105;
        FreeLibrary(module);
        if(result!=42) { fprintf(stderr,"early cached=%lu\n",result);return 4; }
    }
    if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_READ,&key)) return 5;
    DWORD value=0,type,size=4;
    if(RegQueryValueExW(key,L"earlyA",NULL,&type,(BYTE*)&value,&size) || value!=44) return 6;
    RegCloseKey(key);puts("EARLY PASS");return 0;
}
