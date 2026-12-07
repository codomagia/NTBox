#ifndef NTBOX_RELAUNCH_H
#define NTBOX_RELAUNCH_H
/* Same-desktop, same-integrity local launch requests. No credentials cross IPC.
 * The owner retains broker/session context and injects every requested process. */
#define NB_RELAUNCH_CLASS L"NTBox.Launcher.Request.v1"
typedef struct {unsigned char hash[32];wchar_t args[16384];} relaunch_request;
typedef struct {
    const wchar_t *state,*exe,*cwd,*runtime,*args;const unsigned char *hash;
    HANDLE job,main,thread,ready;HWND window;volatile LONG stopping;unsigned status;
} relaunch_server;
static int append_char(wchar_t *out,size_t capacity,size_t *used,wchar_t c) {
    if(*used+1>=capacity)return 0;out[(*used)++]=c;out[*used]=0;return 1;
}
static int quote_arguments(int argc,wchar_t **argv,int first,wchar_t *out,size_t capacity) {
    size_t used=0;out[0]=0;
    for(int i=first;i<argc;i++) {
        const wchar_t *arg=argv[i];wchar_t absolute[32768];
        /* Existing relative files are relative to the caller, not app cwd. */
        if(*arg && arg[0]!=L'-' && GetFileAttributesW(arg)!=INVALID_FILE_ATTRIBUTES) {
            DWORD n=GetFullPathNameW(arg,32768,absolute,NULL);if(!n || n>=32768)return 0;arg=absolute;
        }
        if(i>first && !append_char(out,capacity,&used,L' '))return 0;
        if(!append_char(out,capacity,&used,L'"'))return 0;
        for(const wchar_t *p=arg;;) {
            size_t slashes=0;while(*p==L'\\') {slashes++;p++;}
            size_t count=(*p==L'"' || !*p)?slashes*2:slashes;
            if(*p==L'"')count++;
            while(count--)if(!append_char(out,capacity,&used,L'\\'))return 0;
            if(!*p)break;
            if(!append_char(out,capacity,&used,*p++))return 0;
        }
        if(!append_char(out,capacity,&used,L'"'))return 0;
    }
    return 1;
}
static unsigned forward_request(const wchar_t *state,const unsigned char *hash,const wchar_t *extra,const wchar_t *exe,const wchar_t *runtime) {
    HWND window=FindWindowExW(HWND_MESSAGE,NULL,NB_RELAUNCH_CLASS,state);
    if(!window)return ERROR_NOT_FOUND;
    DWORD pid=0;GetWindowThreadProcessId(window,&pid);
    HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,FALSE,pid);
    if(!process)return IsWindow(window)?ERROR_ACCESS_DENIED:ERROR_RETRY;
    wchar_t owner[32768],self[32768];DWORD chars=32768;
    int same=process && QueryFullProcessImageNameW(process,0,owner,&chars) &&
        GetModuleFileNameW(NULL,self,32768) && !_wcsicmp(owner,self);
    if(!same) {unsigned error=WaitForSingleObject(process,0)==WAIT_OBJECT_0?ERROR_RETRY:ERROR_ACCESS_DENIED;CloseHandle(process);return error;}
    /* Shell may grant this caller foreground rights; pass those to the owner. */
    AllowSetForegroundWindow(pid);
    relaunch_request *request=calloc(1,sizeof(*request));if(!request) {CloseHandle(process);return ERROR_NOT_ENOUGH_MEMORY;}
    memcpy(request->hash,hash,32);wcscpy(request->args,extra);
    COPYDATASTRUCT data={(ULONG_PTR)0x314c424e,sizeof(*request),request};DWORD_PTR answer=0;
    SetLastError(ERROR_SUCCESS);
    LRESULT sent=SendMessageTimeoutW(window,WM_COPYDATA,0,(LPARAM)&data,SMTO_ABORTIFHUNG|SMTO_BLOCK,*extra?15000:500,&answer);
    unsigned error=GetLastError();
    unsigned result=sent && answer?(unsigned)(answer-1):(sent?ERROR_INVALID_DATA:(error?error:ERROR_TIMEOUT));
    /* Empty activation is safe to retry if the owner is busy shutting down.
     * Argument requests keep their timeout: they may already have spawned. */
    if(!sent && !*extra && (result==ERROR_TIMEOUT || result==ERROR_INVALID_WINDOW_HANDLE))result=ERROR_RETRY;
    /* A successful activation can target the last window of a closing process.
     * Keep this requester alive through a short settling interval. If the owner
     * exits or no application window remains, retry state acquisition instead
     * of losing the user's reopen request. No fallback bypasses this check. */
    if(!result && !*extra) {
        if(WaitForSingleObject(process,1000)!=WAIT_TIMEOUT)result=ERROR_RETRY;
        else {
            running_window match={exe,runtime,NULL};EnumWindows(find_running_window,(LPARAM)&match);
            if(!match.window)result=ERROR_RETRY;
        }
    }
    if(result && (!IsWindow(window) || WaitForSingleObject(process,0)==WAIT_OBJECT_0))result=ERROR_RETRY;
    free(request);CloseHandle(process);return result;
}
static LRESULT CALLBACK relaunch_proc(HWND window,UINT message,WPARAM wparam,LPARAM lparam) {
    relaunch_server *server=(relaunch_server*)GetWindowLongPtrW(window,GWLP_USERDATA);
    if(message==WM_NCCREATE) {
        server=((CREATESTRUCTW*)lparam)->lpCreateParams;SetWindowLongPtrW(window,GWLP_USERDATA,(LONG_PTR)server);
    }
    if(message==WM_COPYDATA && server) {
        const COPYDATASTRUCT *data=(const COPYDATASTRUCT*)lparam;
        if(!data || data->dwData!=(ULONG_PTR)0x314c424e || data->cbData!=sizeof(relaunch_request) || !data->lpData)return ERROR_INVALID_DATA+1;
        const relaunch_request *request=data->lpData;
        if(request->args[16383] || memcmp(request->hash,server->hash,32))return ERROR_INVALID_DATA+1;
        if(server->stopping || WaitForSingleObject(server->main,0)!=WAIT_TIMEOUT)return ERROR_RETRY+1;
        if(!request->args[0]) {
            running_window match={server->exe,server->runtime,NULL};EnumWindows(find_running_window,(LPARAM)&match);
            if(!match.window)return ERROR_RETRY+1;
            if(IsIconic(match.window))ShowWindowAsync(match.window,SW_RESTORE);
            SetForegroundWindow(match.window);return 1;
        }
        size_t size=wcslen(server->exe)+wcslen(server->args)+wcslen(request->args)+6;
        if(size>=32768)return ERROR_FILENAME_EXCED_RANGE+1;
        wchar_t *cmd=calloc(size,sizeof(wchar_t));if(!cmd)return ERROR_NOT_ENOUGH_MEMORY+1;
        swprintf(cmd,size,L"\"%ls\" %ls %ls",server->exe,server->args,request->args);
        PROCESS_INFORMATION child={0};unsigned status=0;
        if(!spawn(server->job,server->exe,cmd,server->cwd,&child,0,server->runtime))status=ERROR_PROCESS_ABORTED;
        if(child.hProcess)CloseHandle(child.hProcess);free(cmd);
        return status+1;
    }
    if(message==WM_CLOSE) {DestroyWindow(window);return 0;}
    if(message==WM_DESTROY) {PostQuitMessage(0);return 0;}
    return DefWindowProcW(window,message,wparam,lparam);
}
static DWORD WINAPI relaunch_thread(void *argument) {
    relaunch_server *server=argument;WNDCLASSW cls={0};cls.lpfnWndProc=relaunch_proc;
    cls.hInstance=GetModuleHandleW(NULL);cls.lpszClassName=NB_RELAUNCH_CLASS;
    if(!RegisterClassW(&cls) && GetLastError()!=ERROR_CLASS_ALREADY_EXISTS) {server->status=GetLastError();SetEvent(server->ready);return 0;}
    server->window=CreateWindowExW(0,NB_RELAUNCH_CLASS,server->state,0,0,0,0,0,HWND_MESSAGE,NULL,cls.hInstance,server);
    server->status=server->window?0:GetLastError();SetEvent(server->ready);
    if(server->window) {MSG msg;while(GetMessageW(&msg,NULL,0,0)>0) {TranslateMessage(&msg);DispatchMessageW(&msg);}}
    return 0;
}
static int relaunch_start(relaunch_server *s,const wchar_t *state,const unsigned char *hash,const wchar_t *exe,const wchar_t *cwd,const wchar_t *runtime,const wchar_t *args,HANDLE job,HANDLE main) {
    s->state=state;s->hash=hash;s->exe=exe;s->cwd=cwd;s->runtime=runtime;s->args=args;s->job=job;s->main=main;
    s->ready=CreateEventW(NULL,TRUE,FALSE,NULL);if(!s->ready)return 0;
    s->thread=CreateThread(NULL,0,relaunch_thread,s,0,NULL);if(!s->thread)return 0;
    WaitForSingleObject(s->ready,INFINITE);return s->window && !s->status;
}
static void relaunch_stop(relaunch_server *s) {
    InterlockedExchange(&s->stopping,1);
    if(s->thread) {
        if(s->window)PostMessageW(s->window,WM_CLOSE,0,0);
        WaitForSingleObject(s->thread,INFINITE);CloseHandle(s->thread);s->thread=NULL;
    }
    if(s->ready) {CloseHandle(s->ready);s->ready=NULL;}
}
#endif
