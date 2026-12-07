#ifndef NTBOX_COM_FIXTURE_H
#define NTBOX_COM_FIXTURE_H
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
static const GUID fixture_clsid={0xb1b2586d,0x9d61,0x49cd,{0x8e,0x22,0x6e,0xf8,0xd0,0x55,0xa4,0x09}};
static const GUID fixture_iid={0xb95ab049,0xf828,0x47f2,{0xa1,0x50,0x45,0x93,0x7b,0x8e,0x0b,0x17}};
typedef struct fixture_object fixture_object;
typedef struct {
    HRESULT (STDMETHODCALLTYPE *QueryInterface)(fixture_object*,REFIID,void**);
    ULONG (STDMETHODCALLTYPE *AddRef)(fixture_object*);
    ULONG (STDMETHODCALLTYPE *Release)(fixture_object*);
    HRESULT (STDMETHODCALLTYPE *Value)(fixture_object*,DWORD*);
} fixture_vtable;
struct fixture_object { const fixture_vtable *lpVtbl; LONG refs; DWORD value; };
#endif
