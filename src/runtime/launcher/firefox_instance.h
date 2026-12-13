#ifndef NTBOX_FIREFOX_INSTANCE_H
#define NTBOX_FIREFOX_INSTANCE_H
#include "instance_guard.h"

typedef struct { DWORD pid; HWND window; unsigned matches; } remote_target;
static BOOL CALLBACK find_remote_window(HWND window,LPARAM argument) {
    remote_target *target=(remote_target*)argument;
    DWORD pid=0;
    GetWindowThreadProcessId(window,&pid);
    if(pid!=target->pid)return TRUE;
    wchar_t kind[256];
    int length=GetClassNameW(window,kind,_countof(kind));
    const wchar_t suffix[]=L"_RemoteWindow";
    size_t tail=_countof(suffix)-1;
    if(length>(int)tail && !wcsncmp(kind,L"Mozilla_",8) && !wcscmp(kind+length-tail,suffix)) {
        target->window=window;
        target->matches++;
    }
    return TRUE;
}
static DWORD send_browser_url(HWND browser,LPCWSTR exe,LPCWSTR profile,LPCWSTR url) {
    (void)profile;
    remote_target target={0};
    GetWindowThreadProcessId(browser,&target.pid);
    EnumWindows(find_remote_window,(LPARAM)&target);
    if(target.matches!=1)return ERROR_NOT_FOUND;
    char data[65536]="\xf0\x9f\x94\xa5\xf0\x9f\xa6\x8a";
    size_t used=9;
    wchar_t cwd[32768];
    DWORD length=GetCurrentDirectoryW(_countof(cwd),cwd);
    if(!length || length>=_countof(cwd))return ERROR_INVALID_DATA;
    const wchar_t *fields[]={cwd,exe,url};
    for(size_t i=0;i<_countof(fields);i++) {
        int n=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,fields[i],-1,
            data+used,(int)(sizeof(data)-used),NULL,NULL);
        if(n<=0)return ERROR_INVALID_PARAMETER;
        used+=(size_t)n;
    }
    COPYDATASTRUCT payload={3,(DWORD)used,data};
    DWORD_PTR accepted=0;
    AllowSetForegroundWindow(target.pid);
    SetLastError(ERROR_SUCCESS);
    if(!SendMessageTimeoutW(target.window,WM_COPYDATA,0,(LPARAM)&payload,
                            SMTO_ABORTIFHUNG|SMTO_BLOCK,5000,&accepted)) {
        DWORD error=GetLastError();
        return error?error:ERROR_TIMEOUT;
    }
    return accepted?0:ERROR_INVALID_DATA;
}


static const wchar_t *ff_url(int count, wchar_t **args) {
    const wchar_t *url=count==1?args[0]:count==2 && !_wcsicmp(args[0],L"-url")?args[1]:NULL;
    return url && (!_wcsnicmp(url,L"https://",8) || !_wcsnicmp(url,L"http://",7))?url:NULL;
}

static DWORD ff_enter(const wchar_t *state, const wchar_t *exe, int count,
                      wchar_t **args, HANDLE *launch_guard, BOOL *handled) {
    return instance_enter(state,exe,count,ff_url(count,args),L"MozillaWindowClass",
                          NULL,send_browser_url,launch_guard,handled);
}

static BOOL ff_profile_paths(const wchar_t *state, wchar_t *profile, wchar_t *cache) {
    if(wcslen(state)+32>=32768)return FALSE;
    swprintf(profile,32768,L"%ls\\firefox-profile",state);
    swprintf(cache,32768,L"%ls\\firefox-cache",state);
    return TRUE;
}

static BOOL ff_set_profile(const wchar_t *profile,const wchar_t *cache) {
    return SetEnvironmentVariableW(L"XRE_PROFILE_PATH",profile) &&
           SetEnvironmentVariableW(L"XRE_PROFILE_LOCAL_PATH",cache);
}

#endif
