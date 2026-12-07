#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef LSTATUS (WINAPI *info_fn)(HKEY,LPWSTR,LPDWORD,LPDWORD,LPDWORD,LPDWORD,
    LPDWORD,LPDWORD,LPDWORD,LPDWORD,LPDWORD,PFILETIME);
static LSTATUS info(HKEY h,DWORD *children,DWORD *child_chars,DWORD *values,DWORD *value_chars,DWORD *bytes) {
    return RegQueryInfoKeyW(h,NULL,NULL,NULL,children,child_chars,NULL,values,value_chars,bytes,NULL,NULL);
}
int wmain(int argc,wchar_t **argv) {
    if(argc!=2) return 80;
    HKEY root,h,child,grand,restricted,other;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&root,NULL)) return 1;
    /* Compare imported/materialized base statistics with actual enumeration. */
    DWORD c,mc,v,mv,mb,index=0,expected_v=0,expected_mv=0,expected_mb=0;
    if(info(root,&c,&mc,&v,&mv,&mb)) return 2;
    for(;;index++) {
        wchar_t name[128]; BYTE data[4096]; DWORD chars=128,size=4096;
        LSTATUS st=RegEnumValueW(root,index,name,&chars,NULL,NULL,data,&size);
        if(st==ERROR_NO_MORE_ITEMS) break;
        if(st) return 3;
        expected_v++; if(chars>expected_mv) expected_mv=chars; if(size>expected_mb) expected_mb=size;
    }
    if(v!=expected_v || mv!=expected_mv || mb!=expected_mb || !v) return 4;
    if(RegCreateKeyExW(root,L"InfoCase",0,NULL,0,KEY_ALL_ACCESS,NULL,&h,NULL)) return 5;
    BYTE blob[9]={0}; DWORD word=7;
    if(RegSetValueExW(h,NULL,0,REG_BINARY,NULL,0) ||
       RegSetValueExW(h,L"alpha",0,REG_DWORD,(BYTE*)&word,4) ||
       RegSetValueExW(h,L"длинное",0,REG_BINARY,blob,9)) return 6;
    if(RegCreateKeyExW(h,L"дочерний",0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL) ||
       RegCreateKeyExW(child,L"grandchild",0,NULL,0,KEY_ALL_ACCESS,NULL,&grand,NULL)) return 7;
    if(info(h,&c,&mc,&v,&mv,&mb) || c!=1 || mc!=wcslen(L"дочерний") ||
       v!=3 || mv!=wcslen(L"длинное") || mb!=9) return 8;
    wchar_t cls[8]=L"keep"; DWORD cls_chars=0,max_class=77; FILETIME time={77,77};
    if(RegQueryInfoKeyW(h,cls,&cls_chars,NULL,NULL,NULL,&max_class,NULL,NULL,NULL,NULL,&time) ||
       cls_chars || max_class || wcscmp(cls,L"keep") || time.dwLowDateTime || time.dwHighDateTime) return 9;
    cls_chars=1;
    if(RegQueryInfoKeyW(h,cls,&cls_chars,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL) || cls[0] || cls_chars) return 10;
    if(RegQueryInfoKeyW(h,cls,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)!=ERROR_INVALID_PARAMETER) return 11;
    DWORD reserved=0,security=77;
    if(RegQueryInfoKeyW(h,NULL,NULL,&reserved,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)!=ERROR_INVALID_PARAMETER ||
       RegQueryInfoKeyW(h,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,&security,NULL)!=ERROR_NOT_SUPPORTED || security!=77) return 12;
    if(RegOpenKeyExW(h,NULL,0,KEY_SET_VALUE,&restricted)) return 13;
    if(info(restricted,NULL,NULL,NULL,NULL,NULL)!=ERROR_ACCESS_DENIED || RegCloseKey(restricted)) return 14;
    if(RegOpenKeyExW(h,NULL,0,KEY_QUERY_VALUE,&restricted) || info(restricted,&c,NULL,NULL,NULL,NULL) || c!=1 ||
       RegCloseKey(restricted)) return 15;
    REGSAM view=sizeof(void*)==8?KEY_WOW64_32KEY:KEY_WOW64_64KEY;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS|view,NULL,&other,NULL) ||
       info(other,&c,&mc,&v,&mv,&mb) || c || mc || v || mv || mb || RegCloseKey(other)) return 16;
    info_fn dynamic=(info_fn)GetProcAddress(GetModuleHandleW(L"advapi32.dll"),"RegQueryInfoKeyW");
    if(!dynamic || dynamic(h,NULL,NULL,NULL,&c,NULL,NULL,&v,NULL,&mb,NULL,NULL) || c!=1 || v!=3 || mb!=9) return 17;
    if(RegDeleteKeyW(child,L"grandchild") || info(grand,NULL,NULL,NULL,NULL,NULL)!=ERROR_KEY_DELETED || RegCloseKey(grand) ||
       RegDeleteKeyW(h,L"дочерний") || info(child,NULL,NULL,NULL,NULL,NULL)!=ERROR_KEY_DELETED || RegCloseKey(child)) return 18;
    if(RegDeleteValueW(h,L"длинное") || info(h,&c,&mc,&v,&mv,&mb) || c || mc || v!=2 || mv!=5 || mb!=4) return 19;
    if(RegDeleteKeyW(root,L"InfoCase") || RegCloseKey(h) || info(h,NULL,NULL,NULL,NULL,NULL)!=ERROR_INVALID_HANDLE) return 20;
    if(RegCloseKey(root)) return 21;
    if(RegOpenKeyExW(HKEY_LOCAL_MACHINE,L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion",0,KEY_READ,&h) ||
       info(h,NULL,NULL,&v,NULL,NULL) || !v || RegCloseKey(h)) return 22;
    FILE *f=_wfopen(L"registry-info-result.txt",L"w"); if(!f) return 23;
    fputs("PASS\n",f); fclose(f); return 0;
}
