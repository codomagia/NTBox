
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <dwrite.h>
void nb_proxy_export_start(void);
static INIT_ONCE once=INIT_ONCE_STATIC_INIT;
typedef HRESULT (WINAPI *factory_fn)(DWRITE_FACTORY_TYPE,REFIID,IUnknown **);
static factory_fn original;
static BOOL CALLBACK load_original(PINIT_ONCE context,PVOID parameter,PVOID *result) {
    (void)context;(void)parameter;(void)result;
    wchar_t path[32768];UINT n=GetSystemDirectoryW(path,32768);
    if(!n || n>=32740)return FALSE;
    wcscat(path,L"\\dwrite.dll");
    HMODULE module=LoadLibraryExW(path,NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!module)return FALSE;
    original=(factory_fn)(uintptr_t)GetProcAddress(module,"DWriteCreateFactory");
    return original!=NULL;
}
HRESULT WINAPI ntbox_factory(DWRITE_FACTORY_TYPE type,REFIID iid,IUnknown **factory) {
    if(!InitOnceExecuteOnce(&once,load_original,NULL,NULL))return HRESULT_FROM_WIN32(GetLastError());
#ifndef NTBOX_PROXY_NAMED_EXPORT
    nb_proxy_export_start();
#endif
    return original(type,iid,factory);
}
