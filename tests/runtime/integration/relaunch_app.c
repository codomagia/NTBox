#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
static int closing_window(HKEY key) {
    DWORD run=0,size=4;RegQueryValueExW(key,L"window-run",NULL,NULL,(BYTE*)&run,&size);run++;
    if(RegSetValueExW(key,L"window-run",0,REG_DWORD,(BYTE*)&run,4))return 20;
    HWND window=CreateWindowExW(0,L"STATIC",L"NTBox closing fixture",WS_OVERLAPPEDWINDOW|WS_VISIBLE,0,0,300,180,NULL,NULL,GetModuleHandleW(NULL),NULL);
    if(!window)return 21;
    wchar_t name[64];swprintf(name,64,L"window-run%lu.txt",run);
    FILE *f=_wfopen(name,L"w");if(!f)return 22;fprintf(f,"%lu",GetCurrentProcessId());fclose(f);
    ULONGLONG deadline=GetTickCount64()+15000;
    while(GetTickCount64()<deadline && GetFileAttributesW(L"finish-window.txt")==INVALID_FILE_ATTRIBUTES) {
        MSG msg;while(PeekMessageW(&msg,NULL,0,0,PM_REMOVE)) {TranslateMessage(&msg);DispatchMessageW(&msg);}
        if(run==1 && GetFileAttributesW(L"begin-close.txt")!=INVALID_FILE_ATTRIBUTES) {
            f=_wfopen(L"closing-window.txt",L"w");if(!f)return 23;fclose(f);
            /* The last visible window remains while shutdown is already committed. */
            Sleep(500);break;
        }
        Sleep(10);
    }
    DestroyWindow(window);RegCloseKey(key);return 0;
}
int wmain(int argc,wchar_t **argv) {
    if(argc<2)return 1;
    wchar_t ready[64];if(!GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",ready,64))return 2;
    HKEY key;if(RegCreateKeyExW(HKEY_CURRENT_USER,argv[1],0,NULL,0,KEY_ALL_ACCESS,NULL,&key,NULL))return 3;
    if(argc==3 && !wcscmp(argv[2],L"--closing-window"))return closing_window(key);
    if(argc>2) {
        DWORD value=0,size=4,type=0;
        int cold=!wcscmp(argv[2],L"--cold");
        if(!cold && (RegQueryValueExW(key,L"ready",NULL,&type,(BYTE*)&value,&size) || value!=42))return 4;
        FILE *f=_wfopen(L"forwarded.txt",L"w, ccs=UTF-8");if(!f)return 5;
        for(int i=cold?3:2;i<argc;i++)fwprintf(f,L"arg=%ls\n",argv[i]);fclose(f);
        value=99;if(RegSetValueExW(key,L"forwarded",0,REG_DWORD,(BYTE*)&value,4))return 6;
        RegCloseKey(key);return 0;
    }
    DWORD value=42;if(RegSetValueExW(key,L"ready",0,REG_DWORD,(BYTE*)&value,4))return 7;
    FILE *f=_wfopen(L"owner-ready.txt",L"w");if(!f)return 8;fprintf(f,"%lu",GetCurrentProcessId());fclose(f);
    ULONGLONG deadline=GetTickCount64()+15000;
    while(GetFileAttributesW(L"stop-owner.txt")==INVALID_FILE_ATTRIBUTES && GetTickCount64()<deadline)Sleep(20);
    DWORD size=4;value=0;
    if(RegQueryValueExW(key,L"forwarded",NULL,NULL,(BYTE*)&value,&size) || value!=99)return 9;
    RegCloseKey(key);return 0;
}
