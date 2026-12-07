#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <oleauto.h>
#include <stdio.h>
#include <stdint.h>
#include <wchar.h>
#include <string.h>

static int matrix(const wchar_t *path) {
    if(wcsncmp(path,L"Software\\NTBoxFixture_",22))return 90;
    HKEY key=NULL;LSTATUS st=RegCreateKeyExW(HKEY_CURRENT_USER,path,0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL);
    if(st)return 91;
    DWORD d=42;BYTE b[]={1,2,3};const wchar_t s[]=L"abc",e[]=L"%NTBOX_PROVIDER_EXPAND%",m[]=L"a\0b";
    SetEnvironmentVariableW(L"NTBOX_PROVIDER_EXPAND",L"expanded");
    struct {const wchar_t *name;DWORD type;const void *data;DWORD size;} values[]={
        {L"s",REG_SZ,s,6},{L"e",REG_EXPAND_SZ,e,sizeof(e)},{L"m",REG_MULTI_SZ,m,sizeof(m)},
        {L"d",REG_DWORD,&d,4},{L"b",REG_BINARY,b,3},{L"empty",REG_SZ,s,0},{L"odd",REG_SZ,b,1}
    };
    for(unsigned i=0;i<sizeof(values)/sizeof(*values);i++) {
        st=RegSetValueExW(key,values[i].name,0,values[i].type,values[i].data,values[i].size);
        if(st)break;
    }
    struct {const wchar_t *name;DWORD flags,size;int query_only;} cases[]={
        {L"s",RRF_RT_ANY,64,0},{L"s",RRF_RT_REG_SZ,4,0},{L"s",RRF_RT_REG_SZ|RRF_ZEROONFAILURE,4,0},
        {L"s",RRF_RT_REG_DWORD,64,0},{L"s",RRF_RT_ANY,64,1},{L"e",0,64,0},
        {L"e",RRF_RT_REG_SZ,64,0},{L"e",RRF_RT_REG_EXPAND_SZ,64,0},
        {L"e",RRF_RT_REG_EXPAND_SZ|RRF_NOEXPAND,64,0},{L"e",RRF_RT_REG_SZ|RRF_RT_REG_EXPAND_SZ,64,0},
        {L"e",RRF_NOEXPAND,64,0},{L"m",RRF_RT_REG_MULTI_SZ,64,0},{L"d",RRF_RT_DWORD,64,0},
        {L"b",RRF_RT_DWORD,64,0},{L"missing",RRF_ZEROONFAILURE,8,0},
        {L"s",0x08000000,64,0},{L"s",RRF_SUBKEY_WOW6464KEY|RRF_SUBKEY_WOW6432KEY,64,0},
        {L"empty",RRF_RT_ANY,64,0},{L"odd",RRF_RT_ANY,64,0},{L"s",RRF_RT_REG_SZ,0,0}
    };
    if(!st)for(unsigned i=0;i<sizeof(cases)/sizeof(*cases);i++) {
        BYTE bytes[64];memset(bytes,0xa5,sizeof(bytes));DWORD type=0xdead,size=cases[i].size;
        LSTATUS result=RegGetValueW(key,NULL,cases[i].name,cases[i].flags,&type,cases[i].query_only?NULL:bytes,&size);
        printf("%u:%ld",i,result);
        if(!result || result==ERROR_MORE_DATA)printf(":%lu:%lu",type,size);
        if(!result && !cases[i].query_only)for(unsigned j=0;j<size && j<sizeof(bytes);j++)printf(" %02x",bytes[j]);
        if(result && (cases[i].flags&RRF_ZEROONFAILURE))for(unsigned j=0;j<cases[i].size;j++)printf(" %02x",bytes[j]);
        puts("");
    }
    RegCloseKey(key);
    wchar_t active[64];if(!GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",active,64))RegDeleteTreeW(HKEY_CURRENT_USER,path);
    return st?92:0;
}

static const GUID libid={0xd43abc28,0x9d8d,0x441d,{0xa9,0xa0,0xc2,0x39,0xc7,0x9c,0x0f,0x33}};
typedef struct { USHORT length,capacity; char *buffer; } ansi_name;
typedef LONG (NTAPI *lookup_fn)(HMODULE,void*,USHORT,void**);
static FARPROC direct(HMODULE module,char *text) {
    lookup_fn lookup=(lookup_fn)(uintptr_t)GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"LdrGetProcedureAddress");
    ansi_name name={(USHORT)strlen(text),(USHORT)(strlen(text)+1),text};void *fn=NULL;
    if(!lookup || lookup(module,&name,0,&fn)<0) return NULL;
    return (FARPROC)fn;
}
static int host_read(HMODULE module) {
    LSTATUS (WINAPI *open)(HKEY,LPCWSTR,DWORD,REGSAM,PHKEY)=(void*)direct(module,"RegOpenKeyExW");
    LSTATUS (WINAPI *query)(HKEY,LPCWSTR,LPDWORD,LPDWORD,LPBYTE,LPDWORD)=(void*)direct(module,"RegQueryValueExW");
    LSTATUS (WINAPI *close)(HKEY)=(void*)direct(module,"RegCloseKey");
    HKEY key=NULL;DWORD type=0,size=0;
    if(!open||!query||!close||open(HKEY_LOCAL_MACHINE,L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion",0,KEY_READ,&key))return 1;
    LSTATUS st=query(key,L"ProductName",NULL,&type,NULL,&size);close(key);
    return st || type!=REG_SZ || !size;
}
int wmain(int argc,wchar_t **argv) {
    if(argc==3 && !wcscmp(argv[2],L"--matrix"))return matrix(argv[1]);
    if(argc==3 && !wcscmp(argv[1],L"--generate")) {
        ICreateTypeLib2 *lib=NULL;
        HRESULT hr=CreateTypeLib2(sizeof(void*)==8?SYS_WIN64:SYS_WIN32,argv[2],&lib);
        if(FAILED(hr))return 60;
        hr=ICreateTypeLib2_SetGuid(lib,&libid);
        if(SUCCEEDED(hr))hr=ICreateTypeLib2_SetName(lib,L"NTBoxFixtureTypes");
        if(SUCCEEDED(hr))hr=ICreateTypeLib2_SetVersion(lib,1,0);
        if(SUCCEEDED(hr))hr=ICreateTypeLib2_SetLcid(lib,0);
        if(SUCCEEDED(hr))hr=ICreateTypeLib2_SaveAllChanges(lib);
        ICreateTypeLib2_Release(lib);return FAILED(hr)?61:0;
    }
    HMODULE base=GetModuleHandleW(L"kernelbase.dll");if(!base)return 80;
    if(argc==2 && !wcscmp(argv[1],L"--host-only")) {
        if(host_read(base)||host_read(GetModuleHandleW(L"advapi32.dll")))return 81;
        puts("PROVIDER HOST PASS");return 0;
    }
    if(argc!=2)return 82;
    HKEY key=NULL;DWORD value=42;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL) ||
       RegSetValueExW(key,L"answer",0,REG_DWORD,(BYTE*)&value,4) || RegCloseKey(key))return 1;
    LSTATUS (WINAPI *open)(HKEY,LPCWSTR,DWORD,REGSAM,PHKEY)=(void*)direct(base,"RegOpenKeyExW");
    LSTATUS st=open?open(HKEY_CURRENT_USER,argv[1],0,KEY_READ|KEY_WRITE,&key):127;
    if(st){fprintf(stderr,"KERNELBASE_OPEN=%ld\n",st);return 2;}
    LSTATUS (WINAPI *query)(HKEY,LPCWSTR,LPDWORD,LPDWORD,LPBYTE,LPDWORD)=(void*)direct(base,"RegQueryValueExW");
    LSTATUS (WINAPI *close)(HKEY)=(void*)direct(base,"RegCloseKey");
    DWORD type=0,size=4;value=0;
    if(!query||!close||query(key,L"answer",NULL,&type,(BYTE*)&value,&size)||value!=42)return 3;
    close(key);
    if(host_read(base)||host_read(GetModuleHandleW(L"advapi32.dll")))return 4;
    wchar_t filename[1024];GetModuleFileNameW(NULL,filename,1024);
    wchar_t *slash=wcsrchr(filename,L'\\');if(slash)wcscpy(slash+1,L"types.tlb");
    ITypeLib *local=NULL;HRESULT local_hr=LoadTypeLibEx(filename,REGKIND_NONE,&local);
    if(local)ITypeLib_Release(local);
    if(FAILED(local_hr))return 7;
    wchar_t libpath[1024];DWORD libsize=sizeof(libpath),libtype=0;
    st=RegGetValueW(HKEY_CLASSES_ROOT,L"TypeLib\\{D43ABC28-9D8D-441D-A9A0-C239C79C0F33}\\1.0\\0\\win32",NULL,RRF_RT_REG_SZ,&libtype,libpath,&libsize);
    if(st || libtype!=REG_SZ || wcscmp(libpath,filename))return 8;
    BSTR registered=NULL;HRESULT path_hr=QueryPathOfRegTypeLib(&libid,1,0,0,&registered);
    int path_match=SUCCEEDED(path_hr) && registered && !wcscmp(registered,filename);SysFreeString(registered);
    if(!path_match)return 9;
    ITypeLib *library=NULL;HRESULT hr=LoadRegTypeLib(&libid,1,0,0,&library);
    if(FAILED(hr)){fprintf(stderr,"LOADREGTYPELIB=%08lx\n",(unsigned long)hr);return 5;}
    TLIBATTR *attr=NULL;hr=ITypeLib_GetLibAttr(library,&attr);
    int match=SUCCEEDED(hr)&&IsEqualGUID(&attr->guid,&libid);
    if(attr)ITypeLib_ReleaseTLibAttr(library,attr);
    ITypeLib_Release(library);
    if(!match)return 6;
    puts("PROVIDER PASS");return 0;
}
