#include "com_fixture.h"
#include <stdio.h>
static int value_ok(fixture_object *o) {
    DWORD value=0; HRESULT hr=o->lpVtbl->Value(o,&value); o->lpVtbl->Release(o); return hr==S_OK && value==42;
}
static int create(void) {
    HANDLE before=NULL,after=NULL; GetCurrentActCtx(&before);
    fixture_object *o=NULL; HRESULT hr=CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER,&fixture_iid,(void**)&o);
    GetCurrentActCtx(&after); int same=before==after;
    if(before) ReleaseActCtx(before); if(after) ReleaseActCtx(after);
    if(!same || hr!=S_OK || !o) { fprintf(stderr,"COM create hr=%08lx context_same=%d\n",(unsigned long)hr,same); return 0; }
    int valid=value_ok(o); if(!valid) fputs("COM value mismatch\n",stderr); return valid;
}
static DWORD WINAPI worker(LPVOID unused) {
    (void)unused; if(FAILED(CoInitializeEx(NULL,COINIT_MULTITHREADED))) return 1;
    int ok=create(); CoUninitialize(); return ok?0:2;
}
int wmain(int argc,wchar_t **argv) {
    if(argc!=2) return 80;
    SetEnvironmentVariableW(L"NTBOX_COM_FIXTURE_KEY",argv[1]);
    HKEY h; DWORD answer=42;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&h,NULL) ||
       RegSetValueExW(h,L"answer",0,REG_DWORD,(BYTE*)&answer,4) || RegCloseKey(h)) return 1;
    fixture_object *o=NULL;
    if(CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER,&fixture_iid,(void**)&o)!=CO_E_NOTINITIALIZED || o) return 2;
    if(FAILED(CoInitializeEx(NULL,COINIT_APARTMENTTHREADED))) return 3;
    if(!create()) return 4;
    IClassFactory *factory=NULL;
    typedef HRESULT (WINAPI *get_fn)(REFCLSID,DWORD,void*,REFIID,void**);
    get_fn get=(get_fn)GetProcAddress(GetModuleHandleW(L"ole32.dll"),"CoGetClassObject");
    if(!get || get(&fixture_clsid,CLSCTX_INPROC_SERVER,NULL,&IID_IClassFactory,(void**)&factory)!=S_OK || !factory) return 5;
    if(IClassFactory_CreateInstance(factory,NULL,&fixture_iid,(void**)&o)!=S_OK || !value_ok(o)) return 6;
    void *invalid=NULL;
    if(IClassFactory_CreateInstance(factory,(IUnknown*)factory,&fixture_iid,&invalid)!=CLASS_E_NOAGGREGATION || invalid) return 7;
    IClassFactory_Release(factory);
    DWORD opposite=sizeof(void*)==8?CLSCTX_ACTIVATE_32_BIT_SERVER:CLSCTX_ACTIVATE_64_BIT_SERVER;
    if(CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER|opposite,&fixture_iid,(void**)&o)!=REGDB_E_CLASSNOTREG || o) return 14;
    if(get(&fixture_clsid,CLSCTX_INPROC_SERVER,(void*)1,&IID_IClassFactory,(void**)&o)!=E_INVALIDARG || o) return 15;
    if(CoCreateInstance(&fixture_clsid,NULL,CLSCTX_LOCAL_SERVER,&fixture_iid,(void**)&o)!=REGDB_E_CLASSNOTREG || o) return 8;
    if(CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER,&IID_IClassFactory,(void**)&o)!=E_NOINTERFACE || o) return 9;
    IUnknown *git=NULL;
    if(FAILED(CoCreateInstance(&CLSID_StdGlobalInterfaceTable,NULL,CLSCTX_INPROC_SERVER,&IID_IUnknown,(void**)&git)) || !git) return 10;
    IUnknown_Release(git);
    HANDLE threads[4];
    for(unsigned i=0;i<4;i++) { threads[i]=CreateThread(NULL,0,worker,NULL,0,NULL); if(!threads[i]) return 11; }
    for(unsigned i=0;i<4;i++) {
        DWORD code;
        if(WaitForSingleObject(threads[i],5000)!=WAIT_OBJECT_0 || !GetExitCodeThread(threads[i],&code) || code) return 12;
        CloseHandle(threads[i]);
    }
    CoUninitialize(); FILE *f=_wfopen(L"com-result.txt",L"w"); if(!f) return 13;
    fputs("PASS\n",f); fclose(f); return 0;
}
