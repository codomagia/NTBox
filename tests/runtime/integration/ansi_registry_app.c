#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line=%d error=%lu\n",__LINE__,GetLastError()); return __LINE__; } } while(0)
int wmain(int argc,wchar_t **argv) {
    CHECK(argc==2); HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll"); CHECK(runtime);
    DWORD (WINAPI *check)(HMODULE)=(void*)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(void*)GetProcAddress(runtime,"NtboxCheckModule@4"); CHECK(check && !check(GetModuleHandleW(NULL)));
    char key[1024],name[128],text[256]; wchar_t expected[256];
    CHECK(WideCharToMultiByte(CP_ACP,0,argv[1],-1,key,sizeof(key),NULL,NULL));
    CHECK(WideCharToMultiByte(CP_ACP,0,L"имя",-1,name,sizeof(name),NULL,NULL));
    CHECK(WideCharToMultiByte(CP_ACP,0,L"Текст",-1,text,sizeof(text),NULL,NULL));
    CHECK(MultiByteToWideChar(CP_ACP,0,text,-1,expected,256));
    HKEY parent,h,read_only,other,child; DWORD disposition,type,size,run=0;
    CHECK(!RegOpenKeyExA(HKEY_CURRENT_USER,"Software",0,KEY_READ,&parent));
    char *leaf=strrchr(key,'\\'); CHECK(leaf);
    CHECK(!RegCreateKeyExA(parent,leaf+1,0,NULL,0,KEY_ALL_ACCESS,NULL,&h,&disposition)); CHECK(!RegCloseKey(parent));
    size=4; LSTATUS st=RegQueryValueExA(h,"counter",NULL,&type,(BYTE*)&run,&size);
    CHECK(st==ERROR_FILE_NOT_FOUND || (!st && type==REG_DWORD && size==4)); run++;
    CHECK(!RegSetValueExA(h,"counter",0,REG_DWORD,(BYTE*)&run,4));
    DWORD got=0; size=4; CHECK(!RegQueryValueExW(h,L"counter",NULL,&type,(BYTE*)&got,&size) && got==run);
    CHECK(!RegSetValueExA(h,name,0,REG_SZ,(BYTE*)text,(DWORD)strlen(text)+1));
    wchar_t wide_name[128],wide_value[256]; CHECK(MultiByteToWideChar(CP_ACP,0,name,-1,wide_name,128));
    size=sizeof(wide_value); CHECK(!RegQueryValueExW(h,wide_name,NULL,&type,(BYTE*)wide_value,&size));
    CHECK(type==REG_SZ && !wcscmp(wide_value,expected));
    BYTE data[1024]; size=0; CHECK(!RegQueryValueExA(h,name,NULL,&type,NULL,&size) && size==strlen(text)+1);
    DWORD needed=size; size=1; memset(data,0xcc,sizeof(data));
    CHECK(RegQueryValueExA(h,name,NULL,&type,data,&size)==ERROR_MORE_DATA && size==needed && data[0]==0xcc);
    size=sizeof(data); CHECK(!RegQueryValueExA(h,name,NULL,&type,data,&size) && !strcmp((char*)data,text));
    CHECK(!RegQueryValueExA(h,name,NULL,&type,NULL,NULL) && type==REG_SZ);
    const char multi[]={'A',0,'B',0,0};
    CHECK(!RegSetValueExA(h,"multi",0,REG_MULTI_SZ,(BYTE*)multi,sizeof(multi)));
    size=sizeof(data); CHECK(!RegQueryValueExA(h,"multi",NULL,&type,data,&size) && type==REG_MULTI_SZ && size==sizeof(multi) && !memcmp(data,multi,size));
    const char expandable[]="%TEMP%\\sample";
    CHECK(!RegSetValueExA(h,"expand",0,REG_EXPAND_SZ,(BYTE*)expandable,sizeof(expandable)));
    size=sizeof(data); CHECK(!RegQueryValueExA(h,"expand",NULL,&type,data,&size) && type==REG_EXPAND_SZ && !memcmp(data,expandable,sizeof(expandable)));
    const BYTE binary[]={1,0,0xff,2}; CHECK(!RegSetValueExA(h,"binary",0,REG_BINARY,binary,sizeof(binary)));
    size=sizeof(data); CHECK(!RegQueryValueExA(h,"binary",NULL,&type,data,&size) && size==4 && !memcmp(data,binary,4));
    CHECK(!RegSetValueExA(h,NULL,0,REG_SZ,NULL,0)); size=10;
    CHECK(!RegQueryValueExA(h,NULL,NULL,&type,data,&size) && type==REG_SZ && size==0);
    CHECK(!RegDeleteValueA(h,NULL));
    CHECK(!RegCreateKeyExA(h,"Child",0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL)); CHECK(!RegCloseKey(child));
    CHECK(!RegOpenKeyExA(h,"Child\\\\",0,KEY_READ,&child)); CHECK(!RegCloseKey(child));
    CHECK(RegOpenKeyExA(NULL,"Software",0,KEY_READ,&child)==ERROR_INVALID_HANDLE);
    CHECK(!RegDeleteKeyA(h,"Child")); CHECK(RegOpenKeyExA(h,"Child",0,KEY_READ,&child)==ERROR_FILE_NOT_FOUND);
    CHECK(!RegOpenKeyExA(HKEY_CURRENT_USER,key,0,KEY_READ,&read_only));
    CHECK(RegSetValueExA(read_only,"counter",0,REG_DWORD,(BYTE*)&run,4)==ERROR_ACCESS_DENIED); CHECK(!RegCloseKey(read_only));
    REGSAM view=sizeof(void*)==8?KEY_WOW64_32KEY:KEY_WOW64_64KEY;
    CHECK(!RegCreateKeyExA(HKEY_CURRENT_USER,key,0,NULL,0,KEY_ALL_ACCESS|view,NULL,&other,NULL));
    size=4; CHECK(RegQueryValueExA(other,"counter",NULL,&type,data,&size)==ERROR_FILE_NOT_FOUND);
    CHECK(!RegCreateKeyExW(other,L"ViewChild",0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL)); CHECK(!RegCloseKey(child));
    CHECK(!RegCreateKeyExW(h,L"ViewChild",0,NULL,0,KEY_ALL_ACCESS,NULL,&child,NULL)); CHECK(!RegCloseKey(child));
    CHECK(RegDeleteKeyExW(h,L"ViewChild",view,1)==ERROR_INVALID_PARAMETER);
    CHECK(RegDeleteKeyExW(h,L"ViewChild",KEY_WOW64_32KEY|KEY_WOW64_64KEY,0)==ERROR_INVALID_PARAMETER);
    CHECK(!RegDeleteKeyExW(h,L"ViewChild",view,0));
    CHECK(RegOpenKeyExA(other,"ViewChild",0,KEY_READ,&child)==ERROR_FILE_NOT_FOUND); CHECK(!RegCloseKey(other));
    CHECK(!RegOpenKeyExA(h,"ViewChild",0,KEY_READ,&child)); CHECK(!RegCloseKey(child));
    CHECK(!RegDeleteKeyExA(h,"ViewChild",0,0));
    CHECK(RegOpenKeyExA(h,"ViewChild",0,KEY_READ,&child)==ERROR_FILE_NOT_FOUND);
    LSTATUS (WINAPI *query)(HKEY,LPCSTR,LPDWORD,LPDWORD,LPBYTE,LPDWORD)=(void*)GetProcAddress(GetModuleHandleW(L"advapi32.dll"),"RegQueryValueExA");
    CHECK(query && (void*)query==(void*)RegQueryValueExA); size=4;
    CHECK(!query(h,"counter",NULL,&type,(BYTE*)&got,&size) && got==run); CHECK(!RegCloseKey(h));
    CHECK(!RegOpenKeyExA(HKEY_LOCAL_MACHINE,"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion",0,KEY_READ,&h));
    char system[1024],converted[1024]; size=sizeof(system);
    CHECK(!RegQueryValueExA(h,"ProductName",NULL,&type,(BYTE*)system,&size));
    DWORD wide_size=sizeof(wide_value); CHECK(!RegQueryValueExW(h,L"ProductName",NULL,&type,(BYTE*)wide_value,&wide_size));
    int bytes=WideCharToMultiByte(CP_ACP,0,wide_value,wide_size/2,converted,sizeof(converted),NULL,NULL);
    CHECK(bytes>0 && (DWORD)bytes==size && !memcmp(system,converted,size)); CHECK(!RegCloseKey(h));
    FILE *f=_wfopen(L"ansi-registry-result.txt",L"w"); CHECK(f); fprintf(f,"run=%lu cp=%u\n",run,GetACP()); CHECK(!fclose(f)); return 0;
}
