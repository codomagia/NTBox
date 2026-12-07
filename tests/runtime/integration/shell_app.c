#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <propsys.h>
#include <shellapi.h>
#include <stdio.h>
#include <string.h>
static const GUID set_id={0x9f4c2855,0x9f79,0x4b39,{0xa8,0xd0,0xe1,0xd4,0x2d,0xe1,0xd5,0xf3}};
static const GUID store_iid={0x886d8eeb,0x8cf2,0x4446,{0x8d,0x02,0xcd,0xba,0x1d,0xbd,0xcf,0x99}};
static LRESULT CALLBACK proc(HWND h,UINT m,WPARAM w,LPARAM l) {return DefWindowProcW(h,m,w,l);}
static int check(HWND window,FILE *f,int boxed) {
    IPropertyStore *store=NULL;if(FAILED(SHGetPropertyStoreForWindow(window,&store_iid,(void**)&store)))return 10;
    for(DWORD id=2;id<=5;id++) {
        PROPERTYKEY key={set_id,id};PROPVARIANT v={0};v.vt=VT_LPWSTR;v.pwszVal=L"Application.Original.Value";
        if(FAILED(IPropertyStore_SetValue(store,&key,&v)))return 11;
        PROPVARIANT read={0};if(FAILED(IPropertyStore_GetValue(store,&key,&read)))return 12;
        if(read.vt!=VT_LPWSTR || !read.pwszVal)return 13;
        if(boxed && !wcscmp(read.pwszVal,L"Application.Original.Value"))return 14;
        if(!boxed && wcscmp(read.pwszVal,L"Application.Original.Value"))return 15;
        fwprintf(f,L"property%lu=%ls\n",id,read.pwszVal);PropVariantClear(&read);
    }
    IPropertyStore_Release(store);return 0;
}
int wmain(int argc,wchar_t **argv) {
    if(argc!=2)return 1;CoInitializeEx(NULL,COINIT_APARTMENTTHREADED);
    typedef HRESULT (WINAPI *set_process_id)(LPCWSTR);
    set_process_id app_id=(set_process_id)(void*)GetProcAddress(LoadLibraryW(L"shell32.dll"),"SetCurrentProcessExplicitAppUserModelID");
    if(!app_id || FAILED(app_id(L"Application.Original.ProcessID")))return 22;
    WNDCLASSW cls={0};cls.lpfnWndProc=proc;cls.hInstance=GetModuleHandleW(NULL);cls.lpszClassName=L"NTBoxShellFixture";
    if(!RegisterClassW(&cls))return 2;
    HWND window=CreateWindowExW(0,cls.lpszClassName,L"NTBox shell fixture",WS_OVERLAPPEDWINDOW,0,0,400,200,NULL,NULL,cls.hInstance,NULL);
    if(!window)return 3;
    FILE *f=_wfopen(L"shell-observed.txt",L"w, ccs=UTF-8");if(!f)return 4;
    wchar_t flag[8];int boxed=GetEnvironmentVariableW(L"NTBOX_TASKBAR",flag,8)==1 && flag[0]=='1';
    int st=check(window,f,boxed);if(st)return st;
    /* Dynamic resolution and unrelated tool-window properties remain usable. */
    typedef HRESULT (WINAPI *getter)(HWND,REFIID,void**);
    getter dynamic=(getter)(void*)GetProcAddress(GetModuleHandleW(L"shell32.dll"),"SHGetPropertyStoreForWindow");
    IPropertyStore *store=NULL;if(!dynamic || FAILED(dynamic(window,&store_iid,(void**)&store)))return 16;
    PROPERTYKEY app_key={set_id,5};PROPVARIANT app_value={0};app_value.vt=VT_LPWSTR;app_value.pwszVal=L"Dynamic.Original.Value";
    if(FAILED(IPropertyStore_SetValue(store,&app_key,&app_value)))return 23;
    PROPVARIANT actual={0};if(FAILED(IPropertyStore_GetValue(store,&app_key,&actual)))return 24;
    if(actual.vt!=VT_LPWSTR || (boxed && wcsncmp(actual.pwszVal,L"NTBox.Portable.",15)))return 25;
    PropVariantClear(&actual);IPropertyStore_Release(store);
    HWND ansi=CreateWindowExA(0,"STATIC","ansi main",WS_OVERLAPPEDWINDOW,0,0,100,100,NULL,NULL,cls.hInstance,NULL);
    if(!ansi || check(ansi,f,boxed) || !DestroyWindow(ansi))return 26;
    HWND tool=CreateWindowExA(WS_EX_TOOLWINDOW,"STATIC","tool",WS_OVERLAPPEDWINDOW,0,0,100,100,NULL,NULL,cls.hInstance,NULL);
    if(!tool || check(tool,f,0))return 17;
    if(!DestroyWindow(tool) || !DestroyWindow(window))return 18;
    HKEY key;DWORD run=0,size=4;
    if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL))return 20;
    RegQueryValueExW(key,L"shell-run",NULL,NULL,(BYTE*)&run,&size);run++;
    if(RegSetValueExW(key,L"shell-run",0,REG_DWORD,(BYTE*)&run,4))return 21;
    RegCloseKey(key);fwprintf(f,L"run=%lu\n",run);fclose(f);CoUninitialize();puts("SHELL PASS");return 0;
}
