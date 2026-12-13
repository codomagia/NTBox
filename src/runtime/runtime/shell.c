/* Optional launcher shell identity. Resource routing remains in the usual adapters. */
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <propsys.h>
#include <shellapi.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hooks.h"

static const GUID property_set={0x9f4c2855,0x9f79,0x4b39,{0xa8,0xd0,0xe1,0xd4,0x2d,0xe1,0xd5,0xf3}};
static const GUID store_iid={0x886d8eeb,0x8cf2,0x4446,{0x8d,0x02,0xcd,0xba,0x1d,0xbd,0xcf,0x99}};
static const GUID unknown_iid={0,0,0,{0xc0,0,0,0,0,0,0,0x46}};
static wchar_t identity[80],command[32768],icon[32768],label[1024];
static int enabled;
static HWND WINAPI create_w(DWORD,LPCWSTR,LPCWSTR,DWORD,int,int,int,int,HWND,HMENU,HINSTANCE,LPVOID);
static HWND WINAPI create_a(DWORD,LPCSTR,LPCSTR,DWORD,int,int,int,int,HWND,HMENU,HINSTANCE,LPVOID);
static BOOL WINAPI destroy(HWND);
static HRESULT WINAPI get_store(HWND,REFIID,void **);
static nb_binding bindings[]={
    {"CreateWindowExW",L"user32.dll",create_w,NULL},
    {"CreateWindowExA",L"user32.dll",create_a,NULL},
    {"DestroyWindow",L"user32.dll",destroy,NULL},
    {"SHGetPropertyStoreForWindow",L"shell32.dll",get_store,NULL}
};
#define ORIGINAL(i,type) ((type)(void*)nb_registry_trampoline(bindings[i].original))
static int eligible(HWND window) {
    DWORD pid=0;GetWindowThreadProcessId(window,&pid);
    LONG_PTR style=GetWindowLongPtrW(window,GWL_STYLE),extended=GetWindowLongPtrW(window,GWL_EXSTYLE);
    return pid==GetCurrentProcessId() && !(style&WS_CHILD) && !(extended&WS_EX_TOOLWINDOW) &&
        (!GetWindow(window,GW_OWNER) || (extended&WS_EX_APPWINDOW));
}
static const wchar_t *replacement(REFPROPERTYKEY key) {
    if(memcmp(&key->fmtid,&property_set,sizeof(GUID)))return NULL;
    switch(key->pid) {case 2:return command;case 3:return icon;case 4:return label;case 5:return identity;default:return NULL;}
}
static HRESULT put(IPropertyStore *store,DWORD id,const wchar_t *text) {
    PROPERTYKEY key={property_set,id};PROPVARIANT value={0};
    if(text) {value.vt=VT_LPWSTR;value.pwszVal=(wchar_t*)text;}
    return IPropertyStore_SetValue(store,&key,&value);
}
static void apply(HWND window,int clear) {
    IPropertyStore *store=NULL;
    if(FAILED(ORIGINAL(3,HRESULT (WINAPI *)(HWND,REFIID,void**))(window,&store_iid,(void**)&store)))return;
    /* Set relaunch properties before ID, whose update notifies Explorer. */
    put(store,2,clear?NULL:command);put(store,3,clear?NULL:icon);
    put(store,4,clear?NULL:label);put(store,5,clear?NULL:identity);
    IPropertyStore_Release(store);
}
typedef struct { IPropertyStore iface; LONG refs; IPropertyStore *inner; HWND window; } wrapped;
static HRESULT STDMETHODCALLTYPE query(IPropertyStore *self,REFIID iid,void **out) {
    if(!out)return E_POINTER;
    if(!memcmp(iid,&store_iid,sizeof(GUID)) || !memcmp(iid,&unknown_iid,sizeof(GUID))) {
        *out=self;IPropertyStore_AddRef(self);return S_OK;
    }
    return IPropertyStore_QueryInterface(((wrapped*)self)->inner,iid,out);
}
static ULONG STDMETHODCALLTYPE addref(IPropertyStore *self) {return (ULONG)InterlockedIncrement(&((wrapped*)self)->refs);}
static ULONG STDMETHODCALLTYPE release(IPropertyStore *self) {
    wrapped *w=(wrapped*)self;LONG refs=InterlockedDecrement(&w->refs);
    if(!refs) {IPropertyStore_Release(w->inner);free(w);}return (ULONG)refs;
}
static HRESULT STDMETHODCALLTYPE count(IPropertyStore *self,DWORD *n) {return IPropertyStore_GetCount(((wrapped*)self)->inner,n);}
static HRESULT STDMETHODCALLTYPE at(IPropertyStore *self,DWORD n,PROPERTYKEY *key) {return IPropertyStore_GetAt(((wrapped*)self)->inner,n,key);}
static HRESULT STDMETHODCALLTYPE value(IPropertyStore *self,REFPROPERTYKEY key,PROPVARIANT *v) {return IPropertyStore_GetValue(((wrapped*)self)->inner,key,v);}
static HRESULT STDMETHODCALLTYPE set(IPropertyStore *self,REFPROPERTYKEY key,REFPROPVARIANT v) {
    wrapped *w=(wrapped*)self;const wchar_t *text=key && eligible(w->window)?replacement(key):NULL;
    if(text) {PROPVARIANT forced={0};forced.vt=VT_LPWSTR;forced.pwszVal=(wchar_t*)text;return IPropertyStore_SetValue(w->inner,key,&forced);}
    return IPropertyStore_SetValue(w->inner,key,v);
}
static HRESULT STDMETHODCALLTYPE commit(IPropertyStore *self) {return IPropertyStore_Commit(((wrapped*)self)->inner);}
static IPropertyStoreVtbl vtable={query,addref,release,count,at,value,set,commit};
static HRESULT WINAPI get_store(HWND window,REFIID iid,void **out) {
    HRESULT st=ORIGINAL(3,HRESULT (WINAPI *)(HWND,REFIID,void**))(window,iid,out);
    if(SUCCEEDED(st) && iid && !memcmp(iid,&store_iid,sizeof(GUID)) && out && *out && eligible(window)) {
        wrapped *w=calloc(1,sizeof(*w));if(!w) {IPropertyStore_Release((IPropertyStore*)*out);*out=NULL;return E_OUTOFMEMORY;}
        w->iface.lpVtbl=&vtable;w->refs=1;w->inner=*out;w->window=window;*out=&w->iface;
    }
    return st;
}
static HWND WINAPI create_w(DWORD ex,LPCWSTR cls,LPCWSTR text,DWORD style,int x,int y,int width,int height,HWND parent,HMENU menu,HINSTANCE instance,LPVOID param) {
    HWND window=ORIGINAL(0,HWND (WINAPI *)(DWORD,LPCWSTR,LPCWSTR,DWORD,int,int,int,int,HWND,HMENU,HINSTANCE,LPVOID))(ex,cls,text,style,x,y,width,height,parent,menu,instance,param);
    DWORD error=GetLastError();if(window && eligible(window))apply(window,0);SetLastError(error);return window;
}
static HWND WINAPI create_a(DWORD ex,LPCSTR cls,LPCSTR text,DWORD style,int x,int y,int width,int height,HWND parent,HMENU menu,HINSTANCE instance,LPVOID param) {
    HWND window=ORIGINAL(1,HWND (WINAPI *)(DWORD,LPCSTR,LPCSTR,DWORD,int,int,int,int,HWND,HMENU,HINSTANCE,LPVOID))(ex,cls,text,style,x,y,width,height,parent,menu,instance,param);
    DWORD error=GetLastError();if(window && eligible(window))apply(window,0);SetLastError(error);return window;
}
static BOOL WINAPI destroy(HWND window) {
    int managed=eligible(window);DWORD error=GetLastError();if(managed)apply(window,1);SetLastError(error);
    BOOL result=ORIGINAL(2,BOOL (WINAPI *)(HWND))(window);error=GetLastError();
    if(!result && managed && IsWindow(window))apply(window,0);
    SetLastError(error);return result;
}
unsigned nb_shell_initialize(void) {
    wchar_t flag[8],root[32768],path[32768],relative[1024];
    if(nb_capture || GetEnvironmentVariableW(L"NTBOX_TASKBAR",flag,8)!=1 ||
       (flag[0]!=L'1' && flag[0]!=L'2'))return 0;
    int direct=flag[0]==L'2';
    DWORD n=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768);
    if(!n || n+2048+64>=32768)return ERROR_INVALID_PARAMETER;
    swprintf(path,32768,L"%ls\\.ntbox\\launch.bin",root);FILE *file=_wfopen(path,L"rb");
    if(!file)return ERROR_FILE_NOT_FOUND;
    unsigned char header[40];int ok=fread(header,1,40,file)==40 && !memcmp(header,"NBL1",4) && fread(relative,2,1024,file)==1024 && !relative[1023];fclose(file);
    if(!ok || !*relative || wcschr(relative,L':') || *relative=='/' || *relative=='\\')return ERROR_INVALID_DATA;
    swprintf(path,32768,L"%ls\\%ls",root,relative);for(wchar_t *p=path;*p;p++)if(*p=='/')*p='\\';
    if(wcslen(path)+8>=32768)return ERROR_FILENAME_EXCED_RANGE;
    if(direct)swprintf(command,32768,L"\"%ls\"",path);
    else swprintf(command,32768,L"\"%ls\\Start.exe\"",root);
    swprintf(icon,32768,L"%ls,0",path);
    wchar_t *leaf=wcsrchr(path,L'\\');wcsncpy(label,leaf?leaf+1:path,1023);
    wchar_t *extension=wcsrchr(label,L'.');if(extension && !_wcsicmp(extension,L".exe"))*extension=0;
    uint64_t hash=UINT64_C(14695981039346656037);
    for(const wchar_t *p=root;*p;p++) {hash^=(uint16_t)*p;hash*=UINT64_C(1099511628211);}
    swprintf(identity,80,L"NTBox.Portable.%016llx",(unsigned long long)hash);
    if(!LoadLibraryW(L"user32.dll") || !LoadLibraryW(L"shell32.dll"))return GetLastError();
    enabled=1;return 0;
}
nb_binding *nb_shell_bindings(unsigned *n) {*n=enabled?(unsigned)(sizeof(bindings)/sizeof(*bindings)):0;return bindings;}
