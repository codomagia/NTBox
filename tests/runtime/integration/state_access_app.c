#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <winver.h>

static DWORD probe(const wchar_t *path) {
    HANDLE directory=CreateFileW(path,GENERIC_ALL,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,
                                 OPEN_EXISTING,FILE_FLAG_BACKUP_SEMANTICS,NULL);
    if(directory==INVALID_HANDLE_VALUE) return GetLastError();
    CloseHandle(directory);
    return 0;
}

int wmain(int argc,wchar_t **argv) {
    DWORD ignored=0;
    (void)GetFileVersionInfoSizeW(L"ntbox-test-nonexistent.exe",&ignored);
    if(argc==2) return (int)probe(argv[1]);
    wchar_t root[32768],path[32768];
    DWORD length=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768);
    if(!length || length>=32700) return 20;
    swprintf(path,32768,L"%ls\\.ntbox\\state\\roaming\\owned\\child",root);
    if(probe(path)) return 21;
    swprintf(path,32768,L"%ls\\.ntbox\\state\\roaming\\other",root);
    return probe(path)==ERROR_ACCESS_DENIED?0:22;
}
