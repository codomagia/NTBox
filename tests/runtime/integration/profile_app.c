#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static int string_value(HKEY key,LPCWSTR name,LPCWSTR expected) {
    wchar_t buffer[2048]; DWORD size=sizeof(buffer),type;
    return !RegQueryValueExW(key,name,NULL,&type,(BYTE*)buffer,&size) && type==REG_SZ &&
           size==(wcslen(expected)+1)*2 && !wcscmp(buffer,expected);
}
int wmain(int argc,wchar_t **argv) {
    wchar_t active[64],root[32768],expected[32768];
    if(argc!=2 || !GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",active,64) ||
       !GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768)) return 80;
    HKEY key; if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_ALL_ACCESS,&key)) return 1;
    swprintf(expected,32768,L"%ls\\App",root);
    if(!string_value(key,L"InstallPath",expected)) return 2;
    swprintf(expected,32768,L"\"%ls\\App\\tool.dll\", 103",root);
    if(!string_value(key,L"Tool",expected)) return 3;
    swprintf(expected,32768,L"%ls\\.ntbox\\state\\docs\\",root);
    if(!string_value(key,L"UserDir",expected) || GetFileAttributesW(expected)==INVALID_FILE_ATTRIBUTES) return 4;
    DWORD run=0,type,size=4;
    LSTATUS st=RegQueryValueExW(key,L"Run",NULL,&type,(BYTE*)&run,&size);
    if(st!=0 && st!=ERROR_FILE_NOT_FOUND) return 5;
    run++; DWORD setting=0; size=4;
    if(RegQueryValueExW(key,L"Setting",NULL,&type,(BYTE*)&setting,&size) || type!=REG_DWORD || setting!=(run==1?7:99)) return 6;
    if(run==1) {
        if(!string_value(key,L"Deleted",L"base-value")) return 7;
        swprintf(expected,32768,L"%ls\\App",root);
        if(!string_value(key,L"WritablePath",expected)) return 8;
        if(RegDeleteValueW(key,L"Deleted") || RegDeleteKeyW(key,L"SeedChild")) return 9;
        const wchar_t manual[]=L"manual-path";
        if(RegSetValueExW(key,L"WritablePath",0,REG_SZ,(const BYTE*)manual,sizeof(manual))) return 10;
        setting=99; if(RegSetValueExW(key,L"Setting",0,REG_DWORD,(BYTE*)&setting,4)) return 11;
    } else {
        size=0;
        if(RegQueryValueExW(key,L"Deleted",NULL,&type,NULL,&size)!=ERROR_FILE_NOT_FOUND ||
           !string_value(key,L"WritablePath",L"manual-path")) return 12;
        HKEY child;
        if(RegOpenKeyExW(key,L"SeedChild",0,KEY_READ,&child)!=ERROR_FILE_NOT_FOUND) return 13;
    }
    if(RegSetValueExW(key,L"Run",0,REG_DWORD,(BYTE*)&run,4) || RegCloseKey(key)) return 14;
    FILE *f=_wfopen(L"profile-result.txt",L"w"); if(!f) return 15;
    fprintf(f,"run=%lu seeded=yes bindings=relocated override=preserved\n",run); fclose(f); return 0;
}
