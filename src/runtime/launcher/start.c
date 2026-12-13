#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <bcrypt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "client.h"
#include "inject.h"
#pragma pack(push,1)
typedef struct { char magic[4]; uint32_t version; unsigned char config_hash[32];
    wchar_t exe[1024],cwd[1024],state[1024],args[8192],profile[65]; } plan;
#pragma pack(pop)
_Static_assert(sizeof(plan)==22698,"launch plan layout");
static int hash_file(const wchar_t *path,unsigned char hash[32]) {
    FILE *f=_wfopen(path,L"rb"); if(!f) return 0;
    BCRYPT_ALG_HANDLE alg=NULL; BCRYPT_HASH_HANDLE ctx=NULL;
    int ok=BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,NULL,0)>=0;
    if(ok) ok=BCryptCreateHash(alg,&ctx,NULL,0,NULL,0,0)>=0;
    unsigned char bytes[4096]; size_t n;
    while(ok && (n=fread(bytes,1,sizeof(bytes),f))>0) ok=BCryptHashData(ctx,bytes,(ULONG)n,0)>=0;
    if(ferror(f)) ok=0;
    if(ok) ok=BCryptFinishHash(ctx,hash,32,0)>=0;
    if(ctx) BCryptDestroyHash(ctx);
    if(alg) BCryptCloseAlgorithmProvider(alg,0);
    fclose(f); return ok;
}
/* Resolve relative path beneath executable directory; reject existing reparse components. */
static int resolve(const wchar_t *root,const wchar_t *relative,wchar_t *out) {
    if(!*relative || wcschr(relative,L':') || *relative=='/' || *relative=='\\') return 0;
    if(wcslen(root)+wcslen(relative)+2>=32768) return 0;
    swprintf(out,32768,L"%ls\\%ls",root,relative);
    for(wchar_t *p=out;*p;p++) if(*p=='/') *p='\\';
    wchar_t *start=out+wcslen(root)+1;
    for(wchar_t *p=start;;p++) if(*p=='\\' || !*p) {
        wchar_t saved=*p; *p=0;
        if(!wcscmp(start,L"..")) return 0;
        DWORD attr=GetFileAttributesW(out);
        if(attr!=INVALID_FILE_ATTRIBUTES && (attr&FILE_ATTRIBUTE_REPARSE_POINT)) return 0;
        *p=saved; if(!saved) break; start=p+1;
    }
    return 1;
}
static int mkdirs(wchar_t *path,size_t offset) {
    for(wchar_t *p=path+offset; ;p++) if(*p=='\\' || !*p) {
        wchar_t saved=*p; *p=0;
        if(!CreateDirectoryW(path,NULL) && GetLastError()!=ERROR_ALREADY_EXISTS) { *p=saved; return 0; }
        *p=saved; if(!saved) break;
    }
    return 1;
}
static HANDLE job_new(void) {
    HANDLE job=CreateJobObjectW(NULL,NULL); if(!job) return NULL;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits={0}; limits.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if(!SetInformationJobObject(job,JobObjectExtendedLimitInformation,&limits,sizeof(limits))) { CloseHandle(job); return NULL; }
    return job;
}
/* The last window can disappear before the previous broker releases its state.
 * Probe the same sidecar without modifying state; let shutdown finish before
 * creating a new broker whose readiness deadline would otherwise expire. */
typedef struct {const wchar_t *exe,*runtime;HWND window;} running_window;
static unsigned forward_request(const wchar_t *state,const unsigned char *hash,const wchar_t *extra,const wchar_t *exe,const wchar_t *runtime);
static BOOL CALLBACK find_running_window(HWND window,LPARAM argument) {
    running_window *match=(running_window*)argument;DWORD pid=0;
    if(!IsWindowVisible(window) || GetWindow(window,GW_OWNER) ||
       (GetWindowLongPtrW(window,GWL_EXSTYLE)&WS_EX_TOOLWINDOW))return TRUE;
    GetWindowThreadProcessId(window,&pid);
    HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
    if(!process)return TRUE;
    wchar_t path[32768];DWORD chars=32768;
    int same=QueryFullProcessImageNameW(process,0,path,&chars) && !_wcsicmp(path,match->exe);
    CloseHandle(process);
    if(!same || !nb_runtime_loaded(pid,match->runtime))return TRUE;
    match->window=window;return FALSE;
}
static unsigned wait_state_release(const wchar_t *state,const wchar_t *exe,const wchar_t *runtime,int taskbar,const unsigned char *hash,const wchar_t *extra) {
    static wchar_t path[32768];
    if(wcslen(state)+6>=32768)return ERROR_FILENAME_EXCED_RANGE;
    swprintf(path,32768,L"%ls.lock",state);
    ULONGLONG deadline=GetTickCount64()+60000;
    ULONGLONG next_window_check=0;
    for(;;) {
        HANDLE file=CreateFileW(path,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
        if(file!=INVALID_HANDLE_VALUE) {CloseHandle(file);return 0;}
        unsigned error=GetLastError();
        if(error!=ERROR_SHARING_VIOLATION && error!=ERROR_LOCK_VIOLATION)return error;
        if(taskbar && GetTickCount64()>=next_window_check) {
            unsigned forwarded=forward_request(state,hash,extra,exe,runtime);
            if(!forwarded)return ERROR_ALREADY_EXISTS;
            if(forwarded!=ERROR_NOT_FOUND && forwarded!=ERROR_RETRY)return forwarded;
            next_window_check=GetTickCount64()+200;
        }
        if(GetTickCount64()>=deadline)return ERROR_TIMEOUT;
        Sleep(25);
    }
}
static int spawn(HANDLE job,const wchar_t *exe,wchar_t *cmd,const wchar_t *cwd,PROCESS_INFORMATION *pi,DWORD flags,const wchar_t *runtime) {
    STARTUPINFOEXW si={0};si.StartupInfo.cb=sizeof(STARTUPINFOW);
    HANDLE streams[3]={NULL,NULL,NULL},inherited[3];unsigned count=0;
    DWORD ids[3]={STD_INPUT_HANDLE,STD_OUTPUT_HANDLE,STD_ERROR_HANDLE};
    for(unsigned i=0;i<3;i++) {
        HANDLE source=GetStdHandle(ids[i]);DWORD type=GetFileType(source);
        if(source && source!=INVALID_HANDLE_VALUE && (type==FILE_TYPE_PIPE || type==FILE_TYPE_DISK) &&
           DuplicateHandle(GetCurrentProcess(),source,GetCurrentProcess(),&streams[i],0,TRUE,DUPLICATE_SAME_ACCESS))inherited[count++]=streams[i];
    }
    /* A GUI launcher has no console to supply implicit standard streams. Carry
     * redirected diagnostics explicitly, inheriting ONLY these duplicated handles. */
    SIZE_T bytes=0;int ready=1,attributes_ready=0;
    if(count) {
        InitializeProcThreadAttributeList(NULL,1,0,&bytes);si.lpAttributeList=malloc(bytes);
        attributes_ready=si.lpAttributeList && InitializeProcThreadAttributeList(si.lpAttributeList,1,0,&bytes);
        ready=attributes_ready;
        if(ready)ready=UpdateProcThreadAttribute(si.lpAttributeList,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,inherited,count*sizeof(HANDLE),NULL,NULL);
        si.StartupInfo.cb=sizeof(si);si.StartupInfo.dwFlags=STARTF_USESTDHANDLES;
        si.StartupInfo.hStdInput=streams[0];si.StartupInfo.hStdOutput=streams[1];si.StartupInfo.hStdError=streams[2];
        flags|=EXTENDED_STARTUPINFO_PRESENT;
        /* Captured diagnostics need their pipes, not a newly allocated console. */
        if(!GetConsoleWindow())flags|=CREATE_NO_WINDOW;
    }
    int created=ready && CreateProcessW(exe,cmd,NULL,NULL,count!=0,CREATE_SUSPENDED|flags,NULL,cwd,&si.StartupInfo,pi);
    DWORD error=GetLastError();
    if(si.lpAttributeList) {if(attributes_ready)DeleteProcThreadAttributeList(si.lpAttributeList);free(si.lpAttributeList);}
    for(unsigned i=0;i<3;i++)if(streams[i])CloseHandle(streams[i]);
    if(!created) {SetLastError(error);return 0;}
    unsigned injection=0;
    int assigned=AssignProcessToJobObject(job,pi->hProcess);
    if(assigned && runtime) injection=nb_inject(pi,runtime);
    if(injection) fprintf(stderr,"NTBox initialization failed: %u\n",injection);
    if(!assigned || injection || ResumeThread(pi->hThread)==(DWORD)-1) {
        TerminateProcess(pi->hProcess,1); CloseHandle(pi->hThread); CloseHandle(pi->hProcess); memset(pi,0,sizeof(*pi)); return 0;
    }
    CloseHandle(pi->hThread); pi->hThread=NULL; return 1;
}
#include "relaunch.h"
#include "firefox_instance.h"
#include "chrome_instance.h"
static void observer_record(HANDLE report,const char *text,DWORD bytes) {
    static int warned; DWORD written=0;
    if(report==INVALID_HANDLE_VALUE || !WriteFile(report,text,bytes,&written,NULL) || written!=bytes) {
        if(!warned) fputs("NTBox: capture process report unavailable or incomplete.\n",stderr);
        warned=1;
    }
}
typedef struct { DWORD pid,seen; HANDLE process; int done; } observed_process;
/* A virtual launcher can bypass the application's CreateProcess imports. Observe
 * only descendants in our own job, without changing portable injection policy.
 * This is late attachment: startup calls before attachment cannot be recovered. */
static unsigned capture_wait(HANDLE job,PROCESS_INFORMATION *main,const wchar_t *runtime,const wchar_t *root) {
    observed_process tracked[256]={0}; unsigned count=1;
    tracked[0].pid=main->dwProcessId; tracked[0].done=1;
    wchar_t filename[32768],windows[32768]; FILETIME time; GetSystemTimeAsFileTime(&time);
    if(wcslen(root)+128>=32768) return 65;
    swprintf(filename,32768,L"%ls\\.ntbox\\reports\\capture-processes-%lu-%08lx%08lx.jsonl",root,GetCurrentProcessId(),time.dwHighDateTime,time.dwLowDateTime);
    HANDLE report=CreateFileW(filename,GENERIC_WRITE,FILE_SHARE_READ,NULL,CREATE_NEW,0,NULL);
    if(report==INVALID_HANDLE_VALUE) observer_record(report,"",0);
    DWORD windows_chars=GetWindowsDirectoryW(windows,32768);
    unsigned result=72; int overflow=0;
    while(WaitForSingleObject(main->hProcess,50)==WAIT_TIMEOUT) {
        struct { DWORD assigned,listed; ULONG_PTR ids[256]; } list={0};
        if(!QueryInformationJobObject(job,JobObjectBasicProcessIdList,&list,sizeof(list),NULL)) {
            if(!overflow) {
                char text[128]; int n=snprintf(text,sizeof(text),"{\"version\":1,\"event\":\"observer-error\",\"code\":%lu}\n",GetLastError());
                observer_record(report,text,(DWORD)n); overflow=1;
            }
            continue;
        }
        for(unsigned i=0;i<list.listed && i<256;i++) {
            DWORD pid=(DWORD)list.ids[i]; unsigned slot=0;
            for(;slot<count;slot++) if(tracked[slot].pid==pid) break;
            if(slot==count && count<256) {
                tracked[slot].pid=pid; tracked[slot].seen=GetTickCount(); count++;
                tracked[slot].process=OpenProcess(PROCESS_CREATE_THREAD|PROCESS_QUERY_INFORMATION|PROCESS_VM_OPERATION|PROCESS_VM_READ|PROCESS_VM_WRITE|SYNCHRONIZE,FALSE,pid);
            }
            if(slot>=256) {
                if(!overflow) {
                    const char *error="{\"version\":1,\"event\":\"observer-capacity\",\"code\":4}\n";
                    observer_record(report,error,(DWORD)strlen(error)); overflow=1;
                }
                continue;
            }
            if(tracked[slot].done) continue;
            observed_process *p=&tracked[slot]; DWORD status=0; const char *phase="late-injected";
            if(!p->process) { status=ERROR_ACCESS_DENIED; phase="unobserved"; }
            else if(WaitForSingleObject(p->process,0)!=WAIT_TIMEOUT) { phase="exited-before-observer"; status=ERROR_PROCESS_ABORTED; }
            else if(nb_runtime_loaded(pid,runtime)) { phase="runtime-present"; }
            else if(GetTickCount()-p->seen<250) continue;
            else {
                /* Packed/virtual launchers may still be constructing the real
                 * import tables. Do not patch a GUI child until input-idle.
                 * Console/service children get a longer stabilization window. */
                DWORD idle=WaitForInputIdle(p->process,0);
                if(idle==WAIT_TIMEOUT) continue;
                if(idle==WAIT_FAILED && GetTickCount()-p->seen<1500) continue;
                wchar_t image[32768]; DWORD chars=32768;
                int system=windows_chars && windows_chars<32768 && QueryFullProcessImageNameW(p->process,0,image,&chars) &&
                    !_wcsnicmp(image,windows,windows_chars) && (!image[windows_chars] || image[windows_chars]=='\\');
                if(system) phase="system-process-skipped";
                else { PROCESS_INFORMATION pi={0}; pi.hProcess=p->process; pi.dwProcessId=pid; status=nb_inject_capture_observer(&pi,runtime,root); }
            }
            p->done=1;
            char text[256]; int n=snprintf(text,sizeof(text),"{\"version\":1,\"event\":\"capture-process\",\"pid\":%lu,\"phase\":\"%s\",\"code\":%lu,\"startup_gap_possible\":true}\n",pid,phase,status);
            observer_record(report,text,(DWORD)n);
        }
    }
    DWORD exit_code;
    if(GetExitCodeProcess(main->hProcess,&exit_code)) result=exit_code;
    for(unsigned i=1;i<count;i++) {
        if(!tracked[i].done) {
            char text[256]; int n=snprintf(text,sizeof(text),"{\"version\":1,\"event\":\"capture-process\",\"pid\":%lu,\"phase\":\"exited-or-not-ready\",\"code\":%u,\"startup_gap_possible\":true}\n",tracked[i].pid,(unsigned)ERROR_TIMEOUT);
            observer_record(report,text,(DWORD)n);
        }
        if(tracked[i].process) CloseHandle(tracked[i].process);
    }
    if(report!=INVALID_HANDLE_VALUE) CloseHandle(report); return result;
}
static int launch(int argc,wchar_t **argv) {
    int first=1;
    int taskbar=argc==1 || (argc>1 && !wcscmp(argv[1],L"--taskbar"));
    if(argc>1 && !wcscmp(argv[1],L"--taskbar"))first=2;
    if(first<argc && !wcscmp(argv[first],L"--")) {taskbar=1;first++;}
    if(!taskbar && argc>1 && wcsncmp(argv[1],L"--",2))taskbar=1;
    int capture=argc==2 && !wcscmp(argv[1],L"--capture");
    int registry_test=taskbar || (argc==2 && !wcscmp(argv[1],L"--registry-test"));
    if(!taskbar && (argc!=2 || (wcscmp(argv[1],L"--lifecycle-test") && !registry_test && !capture))) {
        fputs("Use --taskbar for portable launch, --capture for capture; --registry-test/--lifecycle-test retain the test entry points.\n",stderr); return 64;
    }
    static wchar_t extra[16384];
    if(taskbar && !quote_arguments(argc,argv,first,extra,16384))return 64;
    static wchar_t root[32768],filename[32768],exe[32768],cwd[32768],state[32768],broker[32768],cmd[32768];
    DWORD n=GetModuleFileNameW(NULL,root,32768); if(!n || n>=32768) return 65;
    wchar_t *last=wcsrchr(root,L'\\'); if(!last) return 65; *last=0;
    if(!resolve(root,L".ntbox/launch.bin",filename)) return 65;
    FILE *f=_wfopen(filename,L"rb"); if(!f) return 65;
    plan *p=calloc(1,sizeof(plan)); if(!p) { fclose(f); return 65; }
    int valid=fread(p,1,sizeof(*p),f)==sizeof(*p) && fgetc(f)==EOF; fclose(f);
    if(!valid || memcmp(p->magic,"NBL1",4) || (p->version<2 || p->version>5) || p->exe[1023] || p->cwd[1023] || p->state[1023] || p->args[8191] || p->profile[64]) { free(p); return 65; }
    if((p->version==2)!=capture) { free(p); return 64; }
    if(!SetEnvironmentVariableW(L"NTBOX_TASKBAR",taskbar?L"1":NULL)) {free(p);return 74;}
    unsigned char hash[32];
    if(!resolve(root,L"ntbox.toml",filename) || !hash_file(filename,hash) || memcmp(hash,p->config_hash,32)) { free(p); return 66; }
    if(capture) {
        static wchar_t capture_runtime[32768];
        if(!resolve(root,p->exe,exe) || !resolve(root,p->cwd,cwd) ||
           !resolve(root,L".ntbox/runtime/ntbox_runtime.dll",capture_runtime)) { free(p); return 65; }
        if(!SetEnvironmentVariableW(L"NTBOX_MODE",L"capture") ||
           !SetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root)) { free(p); return 74; }
        SetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",NULL);
        SetEnvironmentVariableW(L"NTBOX_PIPE",NULL); SetEnvironmentVariableW(L"NTBOX_SESSION",NULL);
        SetEnvironmentVariableW(L"NTBOX_OWNED_FILE",NULL);
        HANDLE job=job_new(); PROCESS_INFORMATION child={0}; unsigned result=71;
        if(job && wcslen(exe)+wcslen(p->args)+5<32768) {
            swprintf(cmd,32768,L"\"%ls\" %ls",exe,p->args);
            if(spawn(job,exe,cmd,cwd,&child,0,capture_runtime)) {
                result=capture_wait(job,&child,capture_runtime,root);
                CloseHandle(child.hProcess);
            }
        }
        if(job) CloseHandle(job);
        free(p); return (int)result;
    }
    SetEnvironmentVariableW(L"NTBOX_MODE",L"portable");
    if(!resolve(root,p->exe,exe) || !resolve(root,p->cwd,cwd) || !resolve(root,p->state,state) ||
       !resolve(root,L".ntbox/runtime/ntbox_broker.exe",broker)) { free(p); return 65; }
    if(!mkdirs(state,wcslen(root)+1)) { free(p); return 67; }
    if(wcslen(state)+32>=32768) { free(p); return 65; }
    const BOOL browser_policy=p->version==4 || p->version==5;
    static wchar_t profile[32768],cache[32768];
    if(p->version==4) {
        if(!taskbar || p->args[0] || !ff_profile_paths(state,profile,cache) ||
           !mkdirs(profile,wcslen(root)+1) || !mkdirs(cache,wcslen(root)+1) ||
           !ff_set_profile(profile,cache)) { free(p); return 65; }
    }
    if(p->version==5) {
        const wchar_t *name=wcsrchr(exe,L'\\')+1;
        const wchar_t *suffix=NULL;
        if(!_wcsicmp(name,L"chrome.exe"))suffix=L"\\Google\\Chrome\\User Data";
        else if(!_wcsicmp(name,L"brave.exe"))suffix=L"\\BraveSoftware\\Brave-Browser\\User Data";
        if(!taskbar || p->args[0] || !suffix || !chromium_profile_paths(state,suffix,cache,profile) ||
           !mkdirs(cache,wcslen(root)+1) || !SetEnvironmentVariableW(L"LOCALAPPDATA",cache))
            { free(p); return 65; }
    }
    wcscat(state,registry_test?L"\\registry-test.bin":L"\\lifecycle-registry.bin");
    static wchar_t runtime[32768],base_file[32768];
    if(registry_test) {
        if(!resolve(root,L".ntbox/runtime/ntbox_runtime.dll",runtime) ||
           !resolve(root,L".ntbox/owned.bin",filename) ||
           !SetEnvironmentVariableW(L"NTBOX_OWNED_FILE",filename)) { free(p); return 74; }
        if(!resolve(root,L".ntbox/base.bin",base_file) || !resolve(root,L".ntbox/directories.bin",filename)) { free(p); return 65; }
        FILE *dirs=_wfopen(filename,L"rb"); uint32_t head[2];
        int ok=dirs && fread(head,1,8,dirs)==8 && head[0]==0x3144424e && head[1]<=32;
        for(unsigned i=0;ok && i<head[1];i++) {
            wchar_t relative[1024],target[32768],state_dir[32768];
            ok=fread(relative,2,1024,dirs)==1024 && !relative[1023] &&
                resolve(root,relative,target) && resolve(root,p->state,state_dir);
            if(ok) { size_t n=wcslen(state_dir); ok=!_wcsnicmp(target,state_dir,n) && (target[n]==0 || target[n]=='\\'); }
            if(ok) ok=mkdirs(target,wcslen(root)+1);
        }
        if(ok) ok=fgetc(dirs)==EOF;
        if(dirs) fclose(dirs);
        if(!ok) { free(p); return 65; }
    }
    SetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",NULL);
    SetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root);
    unsigned state_status=browser_policy?0:wait_state_release(state,exe,runtime,taskbar,p->config_hash,extra);
    if(state_status==ERROR_ALREADY_EXISTS) {free(p);return 0;}
    if(state_status) {fprintf(stderr,"NTBox state is unavailable: %u\n",state_status);free(p);return 75;}
    unsigned char session[32]; wchar_t hex[65],pipe[128];
    if(BCryptGenRandom(NULL,session,32,BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0) { free(p); return 68; }
    for(unsigned i=0;i<32;i++) swprintf(hex+i*2,3,L"%02x",session[i]);
    swprintf(pipe,128,L"\\\\.\\pipe\\ntbox-%ls",hex);
    SetEnvironmentVariableW(L"NTBOX_SESSION",hex); SetEnvironmentVariableW(L"NTBOX_PIPE",pipe);
    HANDLE broker_job=job_new(),app_job=job_new(); PROCESS_INFORMATION bp={0},ap={0}; unsigned code=69;
    relaunch_server server={0};
    HANDLE instance_guard=NULL;
    if(browser_policy) {
        BOOL handled;
        code=p->version==4?ff_enter(state,exe,argc-first,argv+first,&instance_guard,&handled):
             chrome_enter(state,exe,profile,argc-first,argv+first,&instance_guard,&handled);
        if(code || handled)goto cleanup;
        code=69;
    }
    if(!broker_job || !app_job) goto cleanup;
    if(wcslen(broker)+wcslen(state)+wcslen(pipe)+wcslen(base_file)+wcslen(root)+110>=32768) goto cleanup;
    if(registry_test) swprintf(cmd,32768,L"\"%ls\" \"%ls\" \"%ls\" %ls \"%ls\" \"%ls\"",broker,pipe,state,p->profile,base_file,root);
    else swprintf(cmd,32768,L"\"%ls\" \"%ls\" \"%ls\" %ls",broker,pipe,state,p->profile);
    if(!spawn(broker_job,broker,cmd,root,&bp,CREATE_NO_WINDOW,NULL)) goto cleanup;
    nb_message req={0},res={0}; req.op=NB_QUERY; req.view=32; wcscpy(req.path,L"HKEY_CURRENT_USER\\NTBoxReady");
    if(nb_request(pipe,session,&req,&res,3000) || (res.magic!=0 && res.magic!=2)) { code=70; goto cleanup; }
    if(wcslen(exe)+wcslen(p->args)+wcslen(extra)+6>=32768) goto cleanup;
    swprintf(cmd,32768,L"\"%ls\" %ls %ls",exe,p->args,extra);
    if(!spawn(app_job,exe,cmd,cwd,&ap,0,registry_test?runtime:NULL)) { code=71; goto stop_broker; }
    if(instance_guard) { ReleaseMutex(instance_guard);CloseHandle(instance_guard);instance_guard=NULL; }
    if(taskbar && !browser_policy && !relaunch_start(&server,state,p->config_hash,exe,cwd,runtime,p->args,app_job,ap.hProcess)) {code=76;goto cleanup;}
    HANDLE waits[2]={ap.hProcess,bp.hProcess};
    if(WaitForMultipleObjects(2,waits,FALSE,INFINITE)!=WAIT_OBJECT_0) { code=72; goto cleanup; }
    DWORD app_code; if(!GetExitCodeProcess(ap.hProcess,&app_code)) { code=72; goto cleanup; }
    relaunch_stop(&server);
    /* Prototype policy: main exit ends its whole job; descendants cannot outlive it. */
    TerminateJobObject(app_job,0); code=app_code;
stop_broker:
    req.op=NB_STOP;
    if(nb_request(pipe,session,&req,&res,5000) || res.magic || WaitForSingleObject(bp.hProcess,5000)!=WAIT_OBJECT_0) code=73;
cleanup:
    if(instance_guard) { ReleaseMutex(instance_guard);CloseHandle(instance_guard); }
    relaunch_stop(&server);
    if(app_job) CloseHandle(app_job);
    if(broker_job) CloseHandle(broker_job);
    if(ap.hProcess) { WaitForSingleObject(ap.hProcess,5000); CloseHandle(ap.hProcess); }
    if(bp.hProcess) { WaitForSingleObject(bp.hProcess,5000); CloseHandle(bp.hProcess); }
    SecureZeroMemory(session,32); free(p); return (int)code;
}
/* GUI subsystem avoids creating a console for Explorer/taskbar launches. Pipes
 * supplied by diagnostic callers still receive the usual stderr output. */
int wmain(int argc,wchar_t **argv) {
    ULONGLONG began=GetTickCount64();int result=launch(argc,argv);
    /* One bounded, best-effort report also covers invisible GUI startup errors. */
    static wchar_t report_root[32768],report[32768],temporary[32768];
    DWORD n=GetModuleFileNameW(NULL,report_root,32768);
    wchar_t *last=n && n<32768?wcsrchr(report_root,L'\\'):NULL;
    if(last) {
        *last=0;
        if(resolve(report_root,L".ntbox/reports/launcher-last.json",report) && wcslen(report)+80<32768) {
            swprintf(temporary,32768,L"%ls.%lu.%llu.tmp",report,GetCurrentProcessId(),(unsigned long long)began);
            HANDLE file=CreateFileW(temporary,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
            if(file!=INVALID_HANDLE_VALUE) {
                char text[256];int size=snprintf(text,sizeof(text),"{\"version\":1,\"event\":\"launcher-exit\",\"pid\":%lu,\"exit_code\":%lu,\"duration_ms\":%llu}\n",GetCurrentProcessId(),(DWORD)result,(unsigned long long)(GetTickCount64()-began));
                DWORD written=0;int ok=WriteFile(file,text,(DWORD)size,&written,NULL) && written==(DWORD)size;
                CloseHandle(file);
                if(!ok || !MoveFileExW(temporary,report,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))DeleteFileW(temporary);
            }
        }
    }
    return result;
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE previous,LPWSTR tail,int show) {
    (void)instance;(void)previous;(void)tail;(void)show;
    int argc=0;wchar_t **argv=CommandLineToArgvW(GetCommandLineW(),&argc);
    if(!argv)return 65;
    int result=wmain(argc,argv);LocalFree(argv);return result;
}
