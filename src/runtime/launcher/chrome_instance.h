#ifndef NTBOX_CHROME_INSTANCE_H
#define NTBOX_CHROME_INSTANCE_H
#include "instance_guard.h"

static inline BOOL chromium_profile_paths(LPCWSTR state,LPCWSTR suffix,wchar_t *local,wchar_t *profile) {
    const wchar_t local_suffix[]=L"\\AppDataLocal";
    if(wcslen(state)+_countof(local_suffix)+wcslen(suffix)>32768)return FALSE;
    swprintf(local,32768,L"%ls%ls",state,local_suffix);
    swprintf(profile,32768,L"%ls%ls",local,suffix);
    return TRUE;
}

static inline BOOL chrome_profile_paths(LPCWSTR state,wchar_t *local,wchar_t *profile) {
    return chromium_profile_paths(state,L"\\Google\\Chrome\\User Data",local,profile);
}


static DWORD send_chrome_url(HWND browser,LPCWSTR exe,LPCWSTR profile,LPCWSTR url) {
    (void)browser;
    wchar_t cwd[32768], image[32768];
    HWND window=FindWindowExW(HWND_MESSAGE,NULL,L"Chrome_MessageWindow",profile);
    if(!window)return ERROR_NOT_FOUND;
    DWORD pid=0, chars=_countof(image);
    if(!GetWindowThreadProcessId(window,&pid))return ERROR_NOT_FOUND;
    HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
    if(!process)return GetLastError();
    BOOL matches=QueryFullProcessImageNameW(process,0,image,&chars) && !_wcsicmp(image,exe);
    CloseHandle(process);
    if(!matches)return ERROR_ACCESS_DENIED;
    chars=GetCurrentDirectoryW(_countof(cwd),cwd);
    if(!chars || chars>=_countof(cwd))return ERROR_INVALID_NAME;
    wchar_t data[32768]=L"START";
    size_t offset=6;
    if(offset+chars+1>=_countof(data))return ERROR_BUFFER_OVERFLOW;
    memcpy(data+offset,cwd,(chars+1)*sizeof(*data));
    offset+=chars+1;
    int written=swprintf(data+offset,_countof(data)-offset,L"\"%ls\" \"%ls\"",exe,url);
    if(written<0 || (size_t)written>=_countof(data)-offset)return ERROR_BUFFER_OVERFLOW;
    offset+=(size_t)written+1;
    COPYDATASTRUCT payload={0,(DWORD)(offset*sizeof(*data)),data};
    DWORD_PTR accepted=0;
    AllowSetForegroundWindow(pid);
    SetLastError(ERROR_SUCCESS);
    if(!SendMessageTimeoutW(window,WM_COPYDATA,0,(LPARAM)&payload,
                            SMTO_ABORTIFHUNG|SMTO_BLOCK,5000,&accepted)) {
        const DWORD error=GetLastError();
        return error?error:ERROR_TIMEOUT;
    }
    return accepted?ERROR_SUCCESS:ERROR_REQUEST_REFUSED;
}
static LPCWSTR chrome_url(int count,wchar_t **args) {
    if(!args || count!=1)return NULL;
    LPCWSTR url=args[0];
    size_t scheme=!_wcsnicmp(url,L"https://",8)?8:!_wcsnicmp(url,L"http://",7)?7:0;
    if(!scheme || !url[scheme])return NULL;
    for(LPCWSTR p=url;*p;p++)if(*p==L'"' || *p==L'\\' || iswspace(*p) || *p<32)return NULL;
    return url;
}
static DWORD chrome_enter(LPCWSTR state,LPCWSTR exe,LPCWSTR profile,int count,
                          wchar_t **args,HANDLE *guard,BOOL *handled) {
    return instance_enter(state,exe,count,chrome_url(count,args),L"Chrome_WidgetWin_1",
                          profile,send_chrome_url,guard,handled);
}
#endif
