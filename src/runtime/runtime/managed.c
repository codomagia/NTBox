/* Optional .NET Framework bootstrap. Windows still supplies COM factories. */
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mscoree.h>
#include "hooks.h"

HRESULT nb_managed_prepare(const wchar_t *root,const wchar_t *runtime,const wchar_t *plan) {
    static const GUID clsid={0x90F1A06E,0x7712,0x4762,{0x86,0xB5,0x7A,0x5E,0xBA,0x6B,0xDB,0x02}};
    static const GUID iid={0x90F1A06C,0x7712,0x4762,{0x86,0xB5,0x7A,0x5E,0xBA,0x6B,0xDB,0x02}};
    typedef HRESULT (STDAPICALLTYPE *bind_fn)(LPCWSTR,LPCWSTR,DWORD,REFCLSID,REFIID,LPVOID*);
    wchar_t path[32768];
    if(wcslen(root)+40>=32768) return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
    wcscpy(path,root); wcscat(path,L"\\.ntbox\\runtime\\ntbox_managed.dll");
    /* Never search the application directory for the system CLR shim. */
    wchar_t system[32768]; UINT n=GetSystemDirectoryW(system,32768);
    if(!n || n+13>=32768) return HRESULT_FROM_WIN32(ERROR_PATH_NOT_FOUND);
    wcscat(system,L"\\mscoree.dll");
    HMODULE shim=LoadLibraryW(system);
    if(!shim) return HRESULT_FROM_WIN32(GetLastError());
    bind_fn bind=(bind_fn)GetProcAddress(shim,"CorBindToRuntimeEx");
    if(!bind) { FreeLibrary(shim); return E_NOTIMPL; }
    ICLRRuntimeHost *host=NULL;
    HRESULT hr=bind(runtime,L"wks",0,&clsid,&iid,(void**)&host);
    if(SUCCEEDED(hr)) {
        hr=ICLRRuntimeHost_Start(host);
        if(SUCCEEDED(hr)) {
            DWORD result=0;
            hr=ICLRRuntimeHost_ExecuteInDefaultAppDomain(host,path,L"NTBox.ManagedBootstrap",L"Prepare",plan,&result);
            if(SUCCEEDED(hr)) hr=(HRESULT)result;
        }
        ICLRRuntimeHost_Release(host);
    }
    /* Do not stop the CLR: application objects can outlive this activation. */
    FreeLibrary(shim); return hr;
}
