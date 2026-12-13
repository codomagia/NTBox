#ifndef NTBOX_INSTANCE_GUARD_H
#define NTBOX_INSTANCE_GUARD_H
#include <wctype.h>

typedef struct { LPCWSTR exe; HWND window; LPCWSTR window_class; } existing_instance;
static BOOL CALLBACK find_existing_window(HWND window,LPARAM argument) {
    existing_instance *state=(existing_instance*)argument;
    if(!IsWindowVisible(window) || GetWindow(window,GW_OWNER))return TRUE;
    wchar_t window_class[64];
    if(state->window_class &&
       (!GetClassNameW(window,window_class,_countof(window_class)) ||
        wcscmp(window_class,state->window_class)))return TRUE;
    DWORD pid=0,chars=32768;
    GetWindowThreadProcessId(window,&pid);
    HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
    if(!process)return TRUE;
    wchar_t image[32768];
    int matches=QueryFullProcessImageNameW(process,0,image,&chars) && !_wcsicmp(image,state->exe);
    CloseHandle(process);
    if(!matches)return TRUE;
    state->window=window;
    return FALSE;
}

typedef DWORD (*instance_sender)(HWND,LPCWSTR,LPCWSTR,LPCWSTR);

/* Return a held launch guard for a fresh instance, or the result of relaunch.
 * Wait for the browser IPC endpoint, not merely the appearance of an HWND. */
static DWORD instance_enter(const wchar_t *state, const wchar_t *exe, int count,
                            LPCWSTR url, LPCWSTR window_class, LPCWSTR profile,
                            instance_sender send_url, HANDLE *launch_guard, BOOL *handled) {
    *launch_guard=NULL;
    *handled=FALSE;
    wchar_t lockpath[32768],mutex_name[80];
    if(wcslen(state)+6>=_countof(lockpath))return ERROR_FILENAME_EXCED_RANGE;
    swprintf(lockpath,_countof(lockpath),L"%ls.lock",state);
    unsigned long long fingerprint=14695981039346656037ULL;
    for(const wchar_t *s=state;*s;s++) fingerprint=(fingerprint^towlower(*s))*1099511628211ULL;
    swprintf(mutex_name,_countof(mutex_name),L"Local\\NTBox.%ls.%016llx",
             profile?L"Chromium":L"Firefox.Start",fingerprint);
    HANDLE guard=CreateMutexW(NULL,FALSE,mutex_name);
    if(!guard)return GetLastError();
    DWORD wait=WaitForSingleObject(guard,15000);
    if(wait!=WAIT_OBJECT_0 && wait!=WAIT_ABANDONED) {
        DWORD error=wait==WAIT_TIMEOUT?ERROR_TIMEOUT:GetLastError();
        CloseHandle(guard);
        return error;
    }
    ULONGLONG deadline=GetTickCount64()+12000;
    DWORD error=0;
    for(;;) {
        HANDLE state_lock=CreateFileW(lockpath,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
        if(state_lock!=INVALID_HANDLE_VALUE) { CloseHandle(state_lock); *launch_guard=guard; return 0; }
        error=GetLastError();
        if(error==ERROR_FILE_NOT_FOUND || error==ERROR_PATH_NOT_FOUND) { *launch_guard=guard; return 0; }
        if(error!=ERROR_SHARING_VIOLATION)break;
        if(count && !url) {error=ERROR_NOT_SUPPORTED;break;}
        if(url && profile)error=send_url(NULL,exe,profile,url);
        else {
            existing_instance existing={exe,NULL,window_class};
            EnumWindows(find_existing_window,(LPARAM)&existing);
            error=ERROR_NOT_FOUND;
            if(existing.window) {
                if(url)error=send_url(existing.window,exe,profile,url);
                else {
                    if(IsIconic(existing.window))ShowWindowAsync(existing.window,SW_RESTORE);
                    SetForegroundWindow(existing.window);
                    error=ERROR_SUCCESS;
                }
            }
        }
        if(error!=ERROR_NOT_FOUND) { *handled=TRUE; break; }
        if(GetTickCount64()>=deadline) {error=ERROR_TIMEOUT;break;}
        Sleep(25);
    }
    ReleaseMutex(guard);
    CloseHandle(guard);
    return error;
}

#endif
