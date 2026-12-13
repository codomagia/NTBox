/* Opt-in DLL bootstrap: generic PE entry or first-export initialization.
 * No EXE file modification, no program-specific RVA, no heavy work in DllMain.
 * TLS and imported DLL initializers precede this bootstrap and are not covered.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "client.h"
#ifdef NTBOX_PROXY_NAMED_EXPORT
#include <shellapi.h>
#include "../launcher/firefox_instance.h"
#endif
#ifdef NTBOX_PROXY_CHROME_PROFILE
#include <shellapi.h>
#include "../launcher/chrome_instance.h"
#endif
#ifdef NTBOX_PROXY_ACTIVATE_EXISTING
#include <shellapi.h>
#ifdef NTBOX_PROXY_CHROMIUM_PROFILE_DIR
#include "../launcher/chrome_instance.h"
#else
#include "../launcher/instance_guard.h"
#endif
#endif
#if defined(__i386__)
#define ENTRY_BYTES 5
#define PROXY_MODE "proxy-entry-x86"
#elif defined(__x86_64__)
#define ENTRY_BYTES 14
#define PROXY_MODE "proxy-entry-x64"
#else
#error Unsupported entry thunk architecture
#endif
#pragma pack(push,1)
typedef struct { char magic[4]; uint32_t version; unsigned char config_hash[32];
    wchar_t exe[1024],cwd[1024],state[1024],args[8192],profile[65]; } launch_plan;
#pragma pack(pop)
_Static_assert(sizeof(launch_plan)==22698,"launch plan layout");
#ifndef NTBOX_PROXY_EXPORT_START
static BYTE *original_entry;
static BYTE saved_entry[ENTRY_BYTES];
#else
#undef PROXY_MODE
#ifdef NTBOX_PROXY_NAMED_EXPORT
#define PROXY_MODE "proxy-named-export"
#else
#define PROXY_MODE "proxy-export"
#endif
#endif
static wchar_t root[32768],pipe_name[128];
static unsigned char session[32];
static DWORD broker_pid;
static HANDLE app_job;
static unsigned stage;
#ifdef NTBOX_PROXY_DEPENDENCY_SYMBOL
/* Keep the forwarded implementation in the initial import graph. Reading a
 * volatile anchor retains the import without calling application code here. */
#define NB_STRING_INNER(x) #x
#define NB_STRING(x) NB_STRING_INNER(x)
__declspec(dllimport) void ntbox_dependency_import(void) __asm__(NB_STRING(NTBOX_PROXY_DEPENDENCY_SYMBOL));
static void (*volatile dependency_anchor)(void)=ntbox_dependency_import;
#endif
static void trace_status(const char *phase,unsigned status) {
    wchar_t enabled[2];
    if(GetEnvironmentVariableW(L"NTBOX_PROXY_TRACE",enabled,2)!=1 || enabled[0]!=L'1') return;
    char line[160];DWORD done;
    int n=snprintf(line,sizeof(line),"ntbox-proxy pid=%lu phase=%s stage=%u status=%u\n",GetCurrentProcessId(),phase,stage,status);
    WriteFile(GetStdHandle(STD_ERROR_HANDLE),line,(DWORD)n,&done,NULL);
}

static int combine(const wchar_t *relative,wchar_t *out) {
    if(!*relative || *relative=='/' || *relative=='\\' || wcschr(relative,':') ||
       wcslen(root)+wcslen(relative)+2>=32768) return 0;
    swprintf(out,32768,L"%ls\\%ls",root,relative);
    for(wchar_t *p=out;*p;p++) if(*p=='/') *p='\\';
    wchar_t *start=out+wcslen(root)+1;
    for(wchar_t *p=start;;p++) if(*p=='\\' || !*p) {
        wchar_t saved=*p; *p=0;
        if(!wcscmp(start,L"..") || !wcscmp(start,L".")) return 0;
        DWORD attr=GetFileAttributesW(out);
        if(attr!=INVALID_FILE_ATTRIBUTES && attr&FILE_ATTRIBUTE_REPARSE_POINT) return 0;
        *p=saved; if(!saved) break; start=p+1;
    }
    return 1;
}
static int directories(wchar_t *path) {
    for(wchar_t *p=path+wcslen(root)+1;;p++) if(*p=='\\' || !*p) {
        wchar_t saved=*p; *p=0;
        if(!CreateDirectoryW(path,NULL) && GetLastError()!=ERROR_ALREADY_EXISTS) { *p=saved; return 0; }
        *p=saved; if(!saved) break;
    }
    return 1;
}
static int locate(void) {
    DWORD chars=GetModuleFileNameW(NULL,root,32768);
    if(!chars || chars>=32768) return 0;
    for(unsigned n=0;n<16;n++) {
        wchar_t *last=wcsrchr(root,L'\\'); if(!last) return 0; *last=0;
        wchar_t path[32768];
        if(combine(L".ntbox/launch.bin",path) && GetFileAttributesW(path)!=INVALID_FILE_ATTRIBUTES) return 1;
    }
    return 0;
}
static int config_hash(const wchar_t *path,unsigned char result[32]) {
    FILE *f=_wfopen(path,L"rb"); if(!f) return 0;
    BCRYPT_ALG_HANDLE alg=NULL; BCRYPT_HASH_HANDLE ctx=NULL;
    int ok=BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,NULL,0)>=0;
    if(ok) ok=BCryptCreateHash(alg,&ctx,NULL,0,NULL,0,0)>=0;
    unsigned char bytes[4096]; size_t size;
    while(ok && (size=fread(bytes,1,sizeof(bytes),f))>0) ok=BCryptHashData(ctx,bytes,(ULONG)size,0)>=0;
    if(ferror(f)) ok=0;
    if(ok) ok=BCryptFinishHash(ctx,result,32,0)>=0;
    if(ctx) BCryptDestroyHash(ctx);
    if(alg) BCryptCloseAlgorithmProvider(alg,0);
    fclose(f); return ok;
}
static void record(unsigned status) {
    if(!*root) return;
    wchar_t path[32768];
    if(wcslen(root)+100>=32768) return;
    swprintf(path,32768,L"%ls\\.ntbox\\reports\\proxy-bootstrap-%lu.json",root,GetCurrentProcessId());
    HANDLE file=CreateFileW(path,GENERIC_WRITE,FILE_SHARE_READ,NULL,CREATE_NEW,0,NULL);
    if(file==INVALID_HANDLE_VALUE) return;
    char data[256]; int n=snprintf(data,sizeof(data),"{\"mode\":\"" PROXY_MODE "\",\"pid\":%lu,\"broker_pid\":%lu,\"stage\":%u,\"status\":%u,\"exe_file_patched\":false}\n",GetCurrentProcessId(),broker_pid,stage,status);
    DWORD done; WriteFile(file,data,(DWORD)n,&done,NULL); CloseHandle(file);
}
static unsigned initialize(void) {
    static wchar_t filename[32768],exe[32768],current[32768],cwd[32768],state[32768];
    static wchar_t runtime[32768],broker[32768],base[32768],owned[32768],command[32768];
    stage=1;
    if(!locate() || !combine(L".ntbox/launch.bin",filename)) return 65;
    FILE *file=_wfopen(filename,L"rb"); if(!file) return 65;
    launch_plan *p=calloc(1,sizeof(*p)); if(!p) { fclose(file); return ERROR_NOT_ENOUGH_MEMORY; }
    int valid=fread(p,1,sizeof(*p),file)==sizeof(*p) && fgetc(file)==EOF; fclose(file);
    if(!valid || memcmp(p->magic,"NBL1",4) || (p->version<3 || p->version>5) || p->exe[1023] || p->cwd[1023] || p->state[1023] || p->profile[64] || p->args[0]) { free(p); return 65; }
    unsigned char hash[32];
    if(!combine(L"ntbox.toml",filename) || !config_hash(filename,hash) || memcmp(hash,p->config_hash,32)) { free(p); return 66; }
    if(!combine(p->exe,exe) || !GetModuleFileNameW(NULL,current,32768) || _wcsicmp(exe,current) ||
       !combine(p->cwd,cwd) || !combine(p->state,state) || !combine(L".ntbox/runtime/ntbox_runtime.dll",runtime) ||
       !combine(L".ntbox/runtime/ntbox_broker.exe",broker) || !combine(L".ntbox/base.bin",base) ||
       !combine(L".ntbox/owned.bin",owned)) { free(p); return 65; }
    if(!directories(state) || wcslen(state)+24>=32768) { free(p); return 67; }
    wcscat(state,L"\\registry-test.bin");
    if(!combine(L".ntbox/directories.bin",filename)) { free(p); return 65; }
    FILE *dirs=_wfopen(filename,L"rb"); uint32_t head[2];
    int ok=dirs && fread(head,1,8,dirs)==8 && head[0]==0x3144424e && head[1]<=32;
    for(unsigned i=0;ok && i<head[1];i++) {
        wchar_t relative[1024],target[32768],state_dir[32768];
        ok=fread(relative,2,1024,dirs)==1024 && !relative[1023] && combine(relative,target) && combine(p->state,state_dir);
        if(ok) { size_t n=wcslen(state_dir); ok=!_wcsnicmp(target,state_dir,n) && (!target[n] || target[n]=='\\'); }
        if(ok) ok=directories(target);
    }
    if(ok) ok=fgetc(dirs)==EOF;
    if(dirs) fclose(dirs);
    if(!ok || !SetCurrentDirectoryW(cwd)) { free(p); return 65; }
    stage=2;
    /* Native sandbox launchers can bypass the Win32 CreateProcess adapters.
     * Their statically loaded proxy joins the parent's session at its own OEP;
     * it must never create a second broker/job for the same application. */
    wchar_t inherited_hex[65],inherited_root[32768];
    DWORD inherited_size=GetEnvironmentVariableW(L"NTBOX_SESSION",inherited_hex,65);
    int inherited=inherited_size!=0;
    if(inherited) {
        DWORD root_size=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",inherited_root,32768);
        DWORD pipe_size=GetEnvironmentVariableW(L"NTBOX_PIPE",pipe_name,128);
        if(inherited_size!=64 || !root_size || root_size>=32768 || _wcsicmp(root,inherited_root) ||
           !pipe_size || pipe_size>=128 || wcsncmp(pipe_name,L"\\\\.\\pipe\\ntbox-",15)) { free(p); return ERROR_BAD_ENVIRONMENT; }
        for(unsigned i=0;i<32;i++) {
            unsigned value=0;
            for(unsigned j=0;j<2;j++) {
                wchar_t c=inherited_hex[i*2+j];
                unsigned digit=c>='0' && c<='9'?(unsigned)(c-'0'):c>='a' && c<='f'?(unsigned)(c-'a'+10):16;
                if(digit>15) { free(p); return ERROR_BAD_ENVIRONMENT; }
                value=value*16+digit;
            }
            session[i]=(unsigned char)value;
        }
    }
    if(!SetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root) || !SetEnvironmentVariableW(L"NTBOX_OWNED_FILE",owned) ||
       !SetEnvironmentVariableW(L"NTBOX_MODE",L"portable") ||
       !SetEnvironmentVariableW(L"NTBOX_PROXY_EXE",
#ifdef NTBOX_PROXY_EXPORT_START
           NULL
#else
           exe
#endif
       )) { free(p); return 74; }
    if(!inherited) {
    if(BCryptGenRandom(NULL,session,32,BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0) { free(p); return 68; }
    wchar_t hex[65],owner_pid[16];
    for(unsigned i=0;i<32;i++) swprintf(hex+i*2,3,L"%02x",session[i]);
    swprintf(pipe_name,128,L"\\\\.\\pipe\\ntbox-%ls",hex);
    swprintf(owner_pid,16,L"%lu",GetCurrentProcessId());
    if(!SetEnvironmentVariableW(L"NTBOX_SESSION",hex) || !SetEnvironmentVariableW(L"NTBOX_PIPE",pipe_name) ||
       !SetEnvironmentVariableW(L"NTBOX_BROKER_OWNER_PID",owner_pid)) { free(p); return 74; }
    if(wcslen(broker)+wcslen(state)+wcslen(pipe_name)+wcslen(base)+wcslen(root)+100>=32768) { free(p); return 65; }
    swprintf(command,32768,L"\"%ls\" \"%ls\" \"%ls\" %ls \"%ls\" \"%ls\"",broker,pipe_name,state,p->profile,base,root);
    STARTUPINFOW si={0}; si.cb=sizeof(si); PROCESS_INFORMATION bp={0};
    ok=CreateProcessW(broker,command,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,root,&si,&bp);
    DWORD spawn_error=ok?0:GetLastError();
    SetEnvironmentVariableW(L"NTBOX_BROKER_OWNER_PID",NULL); free(p);
    if(!ok) return spawn_error;
    broker_pid=bp.dwProcessId; CloseHandle(bp.hThread); CloseHandle(bp.hProcess);
    } else free(p);
    nb_message req={0},res={0}; req.op=NB_QUERY; req.view=32; wcscpy(req.path,L"HKEY_CURRENT_USER\\NTBoxReady");
    unsigned status=nb_request(pipe_name,session,&req,&res,5000);
    trace_status("ready",status);
    if(status || (res.magic && res.magic!=2)) return status?status:70;
    stage=3;
    /* Broker was created first; only the application and future children enter this job. */
    if(!inherited) {
    app_job=CreateJobObjectW(NULL,NULL); if(!app_job) return GetLastError();
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits={0}; limits.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if(!SetInformationJobObject(app_job,JobObjectExtendedLimitInformation,&limits,sizeof(limits)) ||
       !AssignProcessToJobObject(app_job,GetCurrentProcess())) return GetLastError();
    }
    HMODULE image=LoadLibraryW(runtime); if(!image) return GetLastError();
    trace_status("loaded",0);
    FARPROC init=GetProcAddress(image,"NtboxInitialize"); if(!init) init=GetProcAddress(image,"NtboxInitialize@4");
    if(!init) return ERROR_PROC_NOT_FOUND;
    typedef DWORD (WINAPI *initializer)(LPVOID);
    trace_status("initializing",0);
    status=((initializer)init)(NULL); stage=4; return status;
}
#if defined(NTBOX_PROXY_CHROME_PROFILE) || defined(NTBOX_PROXY_LOCAL_APPDATA)
/* Some browsers choose an instance before their first VERSION export call. */
static BOOL set_early_local_appdata(unsigned version) {
    static wchar_t file_path[32768],state[32768],local[32768];
    static wchar_t current[32768],expected[32768];
    static launch_plan plan;
    if(!locate() || !combine(L".ntbox/launch.bin",file_path))return FALSE;
    HANDLE file=CreateFileW(file_path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,
                            FILE_ATTRIBUTE_NORMAL,NULL);
    if(file==INVALID_HANDLE_VALUE)return FALSE;
    DWORD size=0;
    BOOL ok=ReadFile(file,&plan,sizeof(plan),&size,NULL) && size==sizeof(plan);
    CloseHandle(file);
    if(!ok || memcmp(plan.magic,"NBL1",4) || plan.version!=version || plan.exe[1023] ||
       !combine(plan.exe,expected))return FALSE;
    DWORD chars=GetModuleFileNameW(NULL,current,_countof(current));
    if(!chars || chars>=_countof(current))return FALSE;
    if(_wcsicmp(expected,current))return TRUE;
    if(plan.state[1023] || !combine(plan.state,state) ||
       wcslen(state)+_countof(L"\\AppDataLocal")>_countof(local))return FALSE;
    swprintf(local,_countof(local),L"%ls\\AppDataLocal",state);
    return SetEnvironmentVariableW(L"LOCALAPPDATA",local);
}
#endif
#ifdef NTBOX_PROXY_EXPORT_START
static volatile LONG export_state,export_owner;
/* Root is selected by the profile's executable, not a program name/argument.
 * Descendants with inherited bundle context retain the parent's process policy. */
void nb_proxy_export_start(void) {
    LONG state=InterlockedCompareExchange(&export_state,0,0);
    if(state==2)return;
    typedef BOOLEAN (NTAPI *callout_fn)(void);
    callout_fn callout=(callout_fn)(uintptr_t)GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"RtlIsThreadWithinLoaderCallout");
    if(!callout)ExitProcess(ERROR_PROC_NOT_FOUND);
    if(callout())return;
    if(InterlockedCompareExchange(&export_state,1,0)) {
        if((DWORD)InterlockedCompareExchange(&export_owner,0,0)==GetCurrentThreadId())return;
        while(InterlockedCompareExchange(&export_state,0,0)==1)Sleep(0);
        return;
    }
    InterlockedExchange(&export_owner,(LONG)GetCurrentThreadId());
    wchar_t path[32768],current[32768],expected[32768],inherited[32768],hex[65];
    if(!locate() || !combine(L".ntbox/launch.bin",path))ExitProcess(65);
    launch_plan *plan=calloc(1,sizeof(*plan));FILE *file=_wfopen(path,L"rb");
    if(!plan || !file)ExitProcess(65);
    int ok=fread(plan,1,sizeof(*plan),file)==sizeof(*plan) && fgetc(file)==EOF;fclose(file);
    if(!ok || memcmp(plan->magic,"NBL1",4) || (plan->version<3 || plan->version>5) || plan->exe[1023] ||
       !combine(plan->exe,expected) || !GetModuleFileNameW(NULL,current,32768))ExitProcess(65);
    unsigned version=plan->version;
    unsigned char expected_hash[32];
    memcpy(expected_hash,plan->config_hash,sizeof(expected_hash));
#if defined(NTBOX_PROXY_NAMED_EXPORT) || defined(NTBOX_PROXY_CHROME_PROFILE)
    static wchar_t state_path[32768],profile_path[32768],cache_path[32768];
#endif
#ifdef NTBOX_PROXY_CHROME_PROFILE
    if(version==5 && (plan->state[1023] || !combine(plan->state,state_path) ||
       !chrome_profile_paths(state_path,cache_path,profile_path)))ExitProcess(ERROR_INVALID_DATA);
#endif
#ifdef NTBOX_PROXY_NAMED_EXPORT
    if(version==4 && (plan->state[1023] || !combine(plan->state,state_path) ||
       !ff_profile_paths(state_path,profile_path,cache_path)))ExitProcess(ERROR_INVALID_DATA);
#endif
    free(plan);
    if(_wcsicmp(expected,current)){InterlockedExchange(&export_state,2);return;}
    DWORD n=GetEnvironmentVariableW(L"NTBOX_SESSION",hex,65);
    if(n) {
        DWORD r=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",inherited,32768);
        if(n!=64 || !r || r>=32768 || _wcsicmp(inherited,root))ExitProcess(ERROR_BAD_ENVIRONMENT);
        InterlockedExchange(&export_state,2);return;
    }
#if defined(NTBOX_PROXY_NAMED_EXPORT) || defined(NTBOX_PROXY_CHROME_PROFILE)
    HANDLE guard=NULL;
#ifdef NTBOX_PROXY_CHROME_PROFILE
    if(version!=5)ExitProcess(ERROR_INVALID_DATA);
#else
    if(version==5)ExitProcess(ERROR_INVALID_DATA);
#endif
    if(version!=3) {
        unsigned char digest[32];
        if(!combine(L"ntbox.toml",path) || !config_hash(path,digest) || memcmp(digest,expected_hash,32))ExitProcess(ERROR_INVALID_DATA);
        /* initialize() also verifies the launch plan hash. Check it before forwarding. */
        const size_t state_len=wcslen(state_path);
        if(state_len+20>=_countof(state_path) || !directories(cache_path))ExitProcess(ERROR_INVALID_DATA);
#ifdef NTBOX_PROXY_NAMED_EXPORT
        if(!directories(profile_path) || !ff_set_profile(profile_path,cache_path))ExitProcess(ERROR_INVALID_DATA);
#endif
        wcscat(state_path,L"\\registry-test.bin");
        int argc=0;
        wchar_t **argv=CommandLineToArgvW(GetCommandLineW(),&argc);
        if(!argv || argc<1)ExitProcess(ERROR_INVALID_PARAMETER);
        BOOL handled;
#ifdef NTBOX_PROXY_CHROME_PROFILE
        unsigned outcome=chrome_enter(state_path,current,profile_path,argc-1,argv+1,&guard,&handled);
#else
        unsigned outcome=ff_enter(state_path,current,argc-1,argv+1,&guard,&handled);
#endif
        LocalFree(argv);
        if(outcome || handled) {stage=2;record(outcome);ExitProcess(outcome);}
#ifdef NTBOX_PROXY_CHROME_PROFILE
        if(!SetEnvironmentVariableW(L"NTBOX_TASKBAR",L"2"))ExitProcess(GetLastError());
#endif
    }
#else
    if(version!=3)ExitProcess(ERROR_INVALID_DATA);
#endif
    unsigned status=initialize();trace_status("finished",status);record(status);
#if defined(NTBOX_PROXY_NAMED_EXPORT) || defined(NTBOX_PROXY_CHROME_PROFILE)
    if(guard) {ReleaseMutex(guard);CloseHandle(guard);}
#endif
    if(status)ExitProcess(status);
    InterlockedExchange(&export_state,2);
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
    (void)reserved;
#ifdef NTBOX_PROXY_DEPENDENCY_SYMBOL
    if(reason==DLL_PROCESS_ATTACH && !dependency_anchor)return FALSE;
#endif
    if(reason==DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(module);
#ifdef NTBOX_PROXY_CHROME_PROFILE
        if(!set_early_local_appdata(5))return FALSE;
#endif
#ifdef NTBOX_PROXY_NAMED_EXPORT
        extern BOOL nb_trigger_install(void);
        if(!nb_trigger_install())return FALSE;
#endif
    }
    return TRUE;
}
#else
#ifdef NTBOX_PROXY_ACTIVATE_EXISTING
/* Handle a repeat before starting a broker. Child-process switches keep
 * their ordinary bootstrap path. */
static DWORD enter_proxy_instance_for_args(int count, wchar_t **args, HANDLE *guard, BOOL *handled) {
#ifdef NTBOX_PROXY_CHROMIUM_PROFILE_DIR
    if(count && !chrome_url(count,args))return ERROR_SUCCESS;
    static wchar_t profile[32768];
#else
    (void)args;
    if(count)return ERROR_SUCCESS;
#endif
    static wchar_t path[32768],state[32768],current[32768],exe[32768];
    static launch_plan plan;
    if(!locate() || !combine(L".ntbox/launch.bin",path))return ERROR_INVALID_DATA;
    FILE *file=_wfopen(path,L"rb");
    if(!file)return ERROR_FILE_NOT_FOUND;
    BOOL ok=fread(&plan,1,sizeof(plan),file)==sizeof(plan) && fgetc(file)==EOF;
    fclose(file);
    if(!ok || memcmp(plan.magic,"NBL1",4) || plan.version!=3 ||
       plan.exe[1023] || plan.state[1023] || !combine(plan.exe,exe))
        return ERROR_INVALID_DATA;
    DWORD length=GetModuleFileNameW(NULL,current,_countof(current));
    if(!length || length>=_countof(current))return ERROR_INVALID_DATA;
    if(_wcsicmp(current,exe))return ERROR_SUCCESS;
    unsigned char hash[32];
    if(!combine(L"ntbox.toml",path) || !config_hash(path,hash) ||
       memcmp(hash,plan.config_hash,sizeof(hash)) || !combine(plan.state,state) ||
       wcslen(state)+_countof(L"\\registry-test.bin")>_countof(state))
        return ERROR_INVALID_DATA;
    wcscat(state,L"\\registry-test.bin");
#ifdef NTBOX_PROXY_CHROMIUM_PROFILE_DIR
    wchar_t relative[2048];
    int chars=swprintf(relative,_countof(relative),L"%ls/AppDataLocal/%ls",
                       plan.state,NTBOX_PROXY_CHROMIUM_PROFILE_DIR);
    if(chars<0 || (size_t)chars>=_countof(relative) || !combine(relative,profile))
        return ERROR_INVALID_DATA;
    return chrome_enter(state,exe,profile,count,args,guard,handled);
#else
    return instance_enter(state,exe,0,NULL,NULL,NULL,NULL,guard,handled);
#endif
}
static DWORD enter_proxy_instance(HANDLE *guard, BOOL *handled) {
    int argc=0;
    wchar_t **argv=CommandLineToArgvW(GetCommandLineW(),&argc);
    if(!argv)return ERROR_INVALID_PARAMETER;
    DWORD status=enter_proxy_instance_for_args(argc-1,argv+1,guard,handled);
    LocalFree(argv);
    return status;
}
#endif
__attribute__((used,noinline)) static void proxy_start(void) {
    DWORD protection,ignored;
    if(!VirtualProtect(original_entry,ENTRY_BYTES,PAGE_EXECUTE_READWRITE,&protection)) ExitProcess(75);
    memcpy(original_entry,saved_entry,ENTRY_BYTES);
    FlushInstructionCache(GetCurrentProcess(),original_entry,ENTRY_BYTES);
    if(!VirtualProtect(original_entry,ENTRY_BYTES,protection,&ignored)) ExitProcess(75);
    wchar_t active[64];
    /* A child already initialized by the ordinary inherited runtime needs no new broker. */
    if(GetModuleHandleW(L"ntbox_runtime.dll") && GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",active,64)) return;
#ifdef NTBOX_PROXY_ACTIVATE_EXISTING
    HANDLE guard=NULL;
    BOOL handled=FALSE;
    DWORD outcome=enter_proxy_instance(&guard,&handled);
    if(outcome || handled) {stage=2;record(outcome);ExitProcess(outcome);}
#endif
    unsigned status=initialize(); trace_status("finished",status);record(status);
#ifdef NTBOX_PROXY_ACTIVATE_EXISTING
    if(guard) {ReleaseMutex(guard);CloseHandle(guard);}
#endif
    if(status) ExitProcess(status);
}
__attribute__((naked)) static void entry_thunk(void) {
#if defined(__i386__)
    __asm__ volatile("pushfl\n\tpushal\n\tcall _proxy_start\n\tpopal\n\tpopfl\n\tjmp *_original_entry");
#else
    /* Preserve integer/flags and FPU/SSE state. Align stack and reserve Win64
     * shadow space outside the 512-byte FXSAVE area before calling C. */
    __asm__ volatile(
        "pushfq\n\tpush %rax\n\tpush %rcx\n\tpush %rdx\n\tpush %rbx\n\t"
        "push %rbp\n\tpush %rsi\n\tpush %rdi\n\tpush %r8\n\tpush %r9\n\t"
        "push %r10\n\tpush %r11\n\tpush %r12\n\tpush %r13\n\tpush %r14\n\tpush %r15\n\t"
        "mov %rsp,%rax\n\tand $-16,%rsp\n\tsub $0x230,%rsp\n\t"
        "mov %rax,0x220(%rsp)\n\tfxsave64 0x20(%rsp)\n\tcall proxy_start\n\t"
        "fxrstor64 0x20(%rsp)\n\tmov 0x220(%rsp),%rsp\n\t"
        "pop %r15\n\tpop %r14\n\tpop %r13\n\tpop %r12\n\tpop %r11\n\tpop %r10\n\t"
        "pop %r9\n\tpop %r8\n\tpop %rdi\n\tpop %rsi\n\tpop %rbp\n\tpop %rbx\n\t"
        "pop %rdx\n\tpop %rcx\n\tpop %rax\n\tpopfq\n\tjmp *original_entry(%rip)");
#endif
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
    (void)reserved;
    if(reason!=DLL_PROCESS_ATTACH) return TRUE;
#ifdef NTBOX_PROXY_DEPENDENCY_SYMBOL
    if(!dependency_anchor) return FALSE;
#endif
    DisableThreadLibraryCalls(module);
#ifdef NTBOX_PROXY_LOCAL_APPDATA
    if(!set_early_local_appdata(3))return FALSE;
#endif
    BYTE *image=(BYTE*)GetModuleHandleW(NULL);
    IMAGE_DOS_HEADER *dos=(IMAGE_DOS_HEADER*)image;
    if(!image || dos->e_magic!=IMAGE_DOS_SIGNATURE || dos->e_lfanew<64 || dos->e_lfanew>1048576) return FALSE;
    IMAGE_NT_HEADERS *nt=(IMAGE_NT_HEADERS*)(image+dos->e_lfanew);
    DWORD rva=nt->OptionalHeader.AddressOfEntryPoint;
    if(nt->Signature!=IMAGE_NT_SIGNATURE ||
#if defined(__i386__)
       nt->FileHeader.Machine!=IMAGE_FILE_MACHINE_I386 || nt->OptionalHeader.Magic!=IMAGE_NT_OPTIONAL_HDR32_MAGIC ||
#else
       nt->FileHeader.Machine!=IMAGE_FILE_MACHINE_AMD64 || nt->OptionalHeader.Magic!=IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
#endif
       !rva || nt->OptionalHeader.SizeOfImage<ENTRY_BYTES || rva>nt->OptionalHeader.SizeOfImage-ENTRY_BYTES) return FALSE;
    original_entry=image+rva; DWORD protection,ignored;
    if(!VirtualProtect(original_entry,ENTRY_BYTES,PAGE_EXECUTE_READWRITE,&protection)) return FALSE;
    memcpy(saved_entry,original_entry,ENTRY_BYTES);
#if defined(__i386__)
    original_entry[0]=0xe9;
    int32_t displacement=(int32_t)((uintptr_t)entry_thunk-(uintptr_t)original_entry-5);
    memcpy(original_entry+1,&displacement,4);
#else
    original_entry[0]=0xff; original_entry[1]=0x25;
    memset(original_entry+2,0,4);
    uintptr_t destination=(uintptr_t)entry_thunk;
    memcpy(original_entry+6,&destination,8);
#endif
    FlushInstructionCache(GetCurrentProcess(),original_entry,ENTRY_BYTES);
    return VirtualProtect(original_entry,ENTRY_BYTES,protection,&ignored);
}

#endif
