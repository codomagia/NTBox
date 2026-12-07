#include "com_fixture.h"
#include <string.h>
__declspec(dllimport) unsigned fixture_dependency(void);
static ULONG STDMETHODCALLTYPE object_add(fixture_object *o) { return InterlockedIncrement(&o->refs); }
static ULONG STDMETHODCALLTYPE object_release(fixture_object *o) {
    ULONG n=InterlockedDecrement(&o->refs); if(!n) HeapFree(GetProcessHeap(),0,o); return n;
}
static HRESULT STDMETHODCALLTYPE object_query(fixture_object *o,REFIID iid,void **out) {
    if(!out) return E_POINTER;
    *out=NULL;
    if(!IsEqualIID(iid,&IID_IUnknown) && !IsEqualIID(iid,&fixture_iid)) return E_NOINTERFACE;
    *out=o; object_add(o); return S_OK;
}
static HRESULT STDMETHODCALLTYPE object_value(fixture_object *o,DWORD *out) {
    if(!out) return E_POINTER;
    *out=o->value; return S_OK;
}
static const fixture_vtable object_methods={object_query,object_add,object_release,object_value};
static ULONG STDMETHODCALLTYPE factory_add(IClassFactory *f) { (void)f; return 2; }
static ULONG STDMETHODCALLTYPE factory_release(IClassFactory *f) { (void)f; return 1; }
static HRESULT STDMETHODCALLTYPE factory_query(IClassFactory *f,REFIID iid,void **out) {
    if(!out) return E_POINTER;
    *out=NULL;
    if(!IsEqualIID(iid,&IID_IUnknown) && !IsEqualIID(iid,&IID_IClassFactory)) return E_NOINTERFACE;
    *out=f; return S_OK;
}
static HRESULT STDMETHODCALLTYPE factory_create(IClassFactory *f,IUnknown *outer,REFIID iid,void **out) {
    (void)f;
    if(!out) return E_POINTER;
    *out=NULL; if(outer) return CLASS_E_NOAGGREGATION;
    /* Executed inside Windows COM activation, before the caller gets its object. */
    wchar_t key[512]; HKEY h; DWORD size=4,type,value=0;
    if(!GetEnvironmentVariableW(L"NTBOX_COM_FIXTURE_KEY",key,512)) return E_UNEXPECTED;
    LSTATUS st=RegOpenKeyExW(HKEY_CURRENT_USER,key,0,KEY_QUERY_VALUE,&h);
    if(st) return HRESULT_FROM_WIN32(st);
    st=RegQueryValueExW(h,L"answer",NULL,&type,(BYTE*)&value,&size); RegCloseKey(h);
    if(st) return HRESULT_FROM_WIN32(st);
    if(type!=REG_DWORD || size!=4) return E_UNEXPECTED;
    if(value!=fixture_dependency()) return E_UNEXPECTED;
    fixture_object *o=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,sizeof(*o)); if(!o) return E_OUTOFMEMORY;
    o->lpVtbl=&object_methods; o->refs=1; o->value=value;
    HRESULT hr=object_query(o,iid,out); object_release(o); return hr;
}
static HRESULT STDMETHODCALLTYPE factory_lock(IClassFactory *f,BOOL lock) { (void)f; (void)lock; return S_OK; }
static IClassFactoryVtbl factory_methods={factory_query,factory_add,factory_release,factory_create,factory_lock};
static IClassFactory factory={&factory_methods};
HRESULT WINAPI DllGetClassObject(REFCLSID clsid,REFIID iid,void **out) {
    if(!out) return E_POINTER;
    *out=NULL; if(!IsEqualCLSID(clsid,&fixture_clsid)) return CLASS_E_CLASSNOTAVAILABLE;
    return factory_query(&factory,iid,out);
}
HRESULT WINAPI DllCanUnloadNow(void) { return S_FALSE; }
