#include "com_fixture.h"
#include <stdio.h>
static const GUID managed_iid={0xE75C9A9E,0x19FA,0x4470,{0xB4,0xE5,0xAF,0xC4,0x69,0xAB,0x6D,0x32}};
static int value_ok(fixture_object *object) {
    DWORD value=0; HRESULT hr=object->lpVtbl->Value(object,&value);
    object->lpVtbl->Release(object); return hr==S_OK && value==42;
}
static int create(void) {
    HANDLE before=NULL,after=NULL; GetCurrentActCtx(&before);
    fixture_object *object=NULL;
    HRESULT hr=CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER,&managed_iid,(void**)&object);
    GetCurrentActCtx(&after); int same=before==after;
    if(before) ReleaseActCtx(before); if(after) ReleaseActCtx(after);
    if(FAILED(hr) || !object || !same) { fprintf(stderr,"managed create %08lx context=%d\n",(unsigned long)hr,same); return 0; }
    return value_ok(object);
}
static DWORD WINAPI worker(LPVOID unused) {
    (void)unused; if(FAILED(CoInitializeEx(NULL,COINIT_MULTITHREADED))) return 1;
    int ok=create(); CoUninitialize(); return ok?0:2;
}
int wmain(void) {
    fixture_object *object=NULL;
    if(CoCreateInstance(&fixture_clsid,NULL,CLSCTX_INPROC_SERVER,&managed_iid,(void**)&object)!=CO_E_NOTINITIALIZED || object) return 1;
    if(FAILED(CoInitializeEx(NULL,COINIT_APARTMENTTHREADED))) return 2;
    if(!create()) return 3;
    IClassFactory *factory=NULL;
    HRESULT hr=CoGetClassObject(&fixture_clsid,CLSCTX_INPROC_SERVER,NULL,&IID_IClassFactory,(void**)&factory);
    if(FAILED(hr) || !factory) return 4;
    hr=IClassFactory_CreateInstance(factory,NULL,&managed_iid,(void**)&object);
    IClassFactory_Release(factory); if(FAILED(hr) || !object || !value_ok(object)) return 5;
    HANDLE threads[4];
    for(unsigned i=0;i<4;i++) { threads[i]=CreateThread(NULL,0,worker,NULL,0,NULL); if(!threads[i]) return 6; }
    for(unsigned i=0;i<4;i++) {
        DWORD code=0;
        if(WaitForSingleObject(threads[i],10000)!=WAIT_OBJECT_0 || !GetExitCodeThread(threads[i],&code) || code) return 7;
        CloseHandle(threads[i]);
    }
    CoUninitialize(); puts("MANAGED PASS"); return 0;
}
