#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
__declspec(dllimport) int WINAPI PluginRun(LPCWSTR,LPCWSTR,DWORD);
typedef int (WINAPI *plugin_fn)(LPCWSTR,LPCWSTR,DWORD);
static plugin_fn plugin(HMODULE module) {
    plugin_fn fn=(plugin_fn)(uintptr_t)GetProcAddress(module,"PluginRun");
    if(!fn) fn=(plugin_fn)(uintptr_t)GetProcAddress(module,"PluginRun@12");
    return fn;
}
typedef struct { LPCWSTR path; unsigned index; } worker;
static DWORD WINAPI work(LPVOID context) {
    worker *w=context;
    for(unsigned i=0;i<8;i++) {
        HMODULE module=LoadLibraryExW(L"late_plugin.dll",NULL,0); if(!module) return 1;
        plugin_fn fn=plugin(module); wchar_t name[32]; swprintf(name,32,L"thread%u",w->index);
        int st=fn?fn(w->path,name,1):2;
        FreeLibrary(module); if(st) return (DWORD)st;
    }
    return 0;
}
int wmain(int argc,wchar_t **argv) {
    wchar_t ready[64];
    if(argc!=2 || !GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",ready,64)) return 80;
    int st=PluginRun(argv[1],L"startup",0); if(st) return st;
    HMODULE late=LoadLibraryW(L"late_plugin.dll"); if(!late) return 81;
    plugin_fn fn=plugin(late); st=fn?fn(argv[1],L"late",1):82;
    FreeLibrary(late); if(st) return st;
    /* Repeated unload/reload through ANSI loader entry points, no registry ANSI calls. */
    late=LoadLibraryA("late_plugin.dll"); if(!late) return 83;
    fn=plugin(late); st=fn?fn(argv[1],L"ansi-loader",1):84; FreeLibrary(late); if(st) return st;
    late=LoadLibraryExA("late_plugin.dll",NULL,0); if(!late) return 85;
    fn=plugin(late); st=fn?fn(argv[1],L"ansi-loader-ex",0):86; FreeLibrary(late); if(st) return st;
    HMODULE fake=LoadLibraryW(L"fake_provider.dll"); if(!fake) return 87;
    typedef long (__cdecl *sentinel_fn)(void*);
    sentinel_fn sentinel=(sentinel_fn)(uintptr_t)GetProcAddress(fake,"RegCloseKey");
    if(!sentinel || sentinel(NULL)!=0x4321 || GetProcAddress(fake,"RegSetValueExW")) { FreeLibrary(fake); return 88; }
    FreeLibrary(fake);
    worker workers[2]={{argv[1],0},{argv[1],1}}; HANDLE threads[2];
    for(unsigned i=0;i<2;i++) { threads[i]=CreateThread(NULL,0,work,&workers[i],0,NULL); if(!threads[i]) return 89; }
    if(WaitForMultipleObjects(2,threads,TRUE,10000)!=WAIT_OBJECT_0) return 92;
    for(unsigned i=0;i<2;i++) { DWORD result; GetExitCodeThread(threads[i],&result); CloseHandle(threads[i]); if(result) return (int)result; }
    HKEY key;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_READ,&key)) return 93;
    DWORD startup=0,loaded=0,size=4,type;
    if(RegQueryValueExW(key,L"startup",NULL,&type,(BYTE*)&startup,&size)) return 94;
    size=4; if(RegQueryValueExW(key,L"late",NULL,&type,(BYTE*)&loaded,&size)) return 95;
    for(unsigned i=0;i<2;i++) {
        wchar_t name[32]; DWORD count=0; size=4; swprintf(name,32,L"thread%u",i);
        if(RegQueryValueExW(key,name,NULL,&type,(BYTE*)&count,&size) || count!=startup*8) return 97;
    }
    RegCloseKey(key);
    FILE *f=_wfopen(L"modules-result.txt",L"w"); if(!f) return 96;
    fprintf(f,"startup=%lu late=%lu\n",startup,loaded); fclose(f); return 0;
}
