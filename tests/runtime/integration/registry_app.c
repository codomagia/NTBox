#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
/* Deliberately uses ordinary Win32 API, no NTBox client calls. */
int wmain(int argc,wchar_t **argv) {
    wchar_t ready[64];
    if(!GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",ready,64) || wcscmp(ready,L"registry-iat-v1")) return 80;
    if(argc!=2) return 81;
    HKEY h; DWORD disposition,type,size,value=0;
    HKEY parent;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software",0,KEY_READ,&parent)) return 28;
    const wchar_t *leaf=wcsrchr(argv[1],L'\\'); if(!leaf) return 29;
    if(RegCreateKeyExW(parent,leaf+1,0,NULL,0,KEY_ALL_ACCESS,NULL,&h,&disposition)) return 1;
    if(RegCloseKey(parent)) return 30;
    size=sizeof(value); LSTATUS st=RegQueryValueExW(h,L"counter",NULL,&type,(BYTE*)&value,&size);
    if(st!=ERROR_FILE_NOT_FOUND && st!=0) return 2;
    if(st==0 && (type!=REG_DWORD || size!=4)) return 3;
    if((st==ERROR_FILE_NOT_FOUND && disposition!=REG_CREATED_NEW_KEY) ||
        (!st && disposition!=REG_OPENED_EXISTING_KEY)) return 20;
    unsigned old=value; value++;
    if(RegSetValueExW(h,L"counter",0,REG_DWORD,(BYTE*)&value,4)) return 4;
    DWORD got=0; size=2;
    if(RegQueryValueExW(h,L"counter",NULL,&type,(BYTE*)&got,&size)!=ERROR_MORE_DATA || size!=4 || got) return 5;
    size=4;
    if(RegQueryValueExW(h,L"counter",NULL,&type,(BYTE*)&got,&size) || got!=value) return 6;
    BYTE binary[]={1,0,2},readback[3]; size=sizeof(readback);
    if(RegSetValueExW(h,NULL,0,REG_BINARY,binary,sizeof(binary)) ||
        RegQueryValueExW(h,NULL,NULL,&type,readback,&size) || type!=REG_BINARY || size!=3 ||
        memcmp(binary,readback,3) || RegDeleteValueW(h,NULL)) return 31;
    const wchar_t *text=L"Значение";
    if(RegSetValueExW(h,L"текст",0,REG_SZ,(const BYTE*)text,(DWORD)(wcslen(text)+1)*2)) return 7;
    if(RegDeleteValueW(h,L"текст")) return 8;
    size=0; if(RegQueryValueExW(h,L"текст",NULL,&type,NULL,&size)!=ERROR_FILE_NOT_FOUND) return 9;
    wchar_t value_name[128]; DWORD value_chars=128; size=4; got=0;
    if(RegEnumValueW(h,0,value_name,&value_chars,NULL,&type,(BYTE*)&got,&size) ||
        wcscmp(value_name,L"counter") || got!=value || type!=REG_DWORD) return 21;
    HKEY read_only;
    wchar_t trailing[512]; swprintf(trailing,512,L"%ls\\\\",argv[1]);
    if(RegOpenKeyExW(HKEY_CURRENT_USER,trailing,0,KEY_READ,&read_only) || RegCloseKey(read_only)) return 32;
    /* A repeated separator inside the subkey must route to the same owned key. */
    wchar_t repeated[512];
    if(swprintf(repeated,512,L"Software\\\\%ls",leaf+1)<0) return 34;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,repeated,0,KEY_READ,&read_only)) return 35;
    got=0; size=sizeof(got);
    if(RegQueryValueExW(read_only,L"counter",NULL,&type,(BYTE*)&got,&size) || got!=value || RegCloseKey(read_only)) return 36;
    if(RegOpenKeyExW(NULL,L"Software",0,KEY_READ,&read_only)!=ERROR_INVALID_HANDLE) return 33;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_READ,&read_only)) return 22;
    if(RegSetValueExW(read_only,L"counter",0,REG_DWORD,(BYTE*)&value,4)!=ERROR_ACCESS_DENIED) return 23;
    if(RegCloseKey(read_only)) return 24;
    HKEY other_view;
    REGSAM other=sizeof(void*)==8?KEY_WOW64_32KEY:KEY_WOW64_64KEY;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS|other,NULL,&other_view,NULL)) return 25;
    size=4;
    if(RegQueryValueExW(other_view,L"counter",NULL,&type,(BYTE*)&got,&size)!=ERROR_FILE_NOT_FOUND) return 26;
    if(RegCloseKey(other_view)) return 27;
    HKEY child;
    if(RegCreateKeyExW(h,L"Child",0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL)) return 10;
    if(RegCloseKey(child)) return 11;
    wchar_t name[128]; DWORD chars=128;
    if(RegEnumKeyExW(h,0,name,&chars,NULL,NULL,NULL,NULL) || wcscmp(name,L"Child")) return 12;
    if(RegDeleteKeyW(h,L"Child")) return 13;
    if(RegOpenKeyExW(h,L"Missing",0,KEY_READ,&child)!=ERROR_FILE_NOT_FOUND) return 14;
    if(RegCloseKey(h)) return 15;
    if(RegCloseKey(h)!=ERROR_INVALID_HANDLE) return 16;
    /* A system read outside owned roots must still reach Windows. */
    if(RegOpenKeyExW(HKEY_LOCAL_MACHINE,L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion",0,KEY_READ,&h)) return 17;
    if(RegCloseKey(h)) return 18;
    FILE *f=_wfopen(L"registry-result.txt",L"w"); if(!f) return 19;
    fprintf(f,"old=%u new=%lu disposition=%lu\n",old,value,disposition); fclose(f);
    return 0;
}
