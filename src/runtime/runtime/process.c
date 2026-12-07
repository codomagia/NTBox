#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "hooks.h"
#include "inject.h"
#define NB_PROCESS_CALL(name,...) ((__typeof__(&name))(void*)nb_registry_trampoline((FARPROC)(void*)name))(__VA_ARGS__)
#define CreateProcessW(...) NB_PROCESS_CALL(CreateProcessW,__VA_ARGS__)
#define CreateProcessAsUserW(...) NB_PROCESS_CALL(CreateProcessAsUserW,__VA_ARGS__)

#define ENV_LIMIT 65536u
static const wchar_t *protected_names[]={L"NTBOX_SESSION",L"NTBOX_PIPE",L"NTBOX_BUNDLE_ROOT",L"NTBOX_OWNED_FILE",L"NTBOX_MODE",L"NTBOX_PROXY_EXE",L"NTBOX_TASKBAR"};
static wchar_t context[7][32768],runtime_path[32768];
/* NBP1: version, flags (main-only / restricted native / prefer System32), config digest.
 * Every current launch variant requires this policy. */
static uint32_t process_flags;
static unsigned load_process_policy(void) {
    wchar_t path[32768];unsigned char launch[40]={0},policy[44]={0};uint32_t version=0;
    if(wcslen(context[2])+32>=32768)return ERROR_FILENAME_EXCED_RANGE;
    swprintf(path,32768,L"%ls\\.ntbox\\launch.bin",context[2]);
    FILE *file=_wfopen(path,L"rb");
    if(file) {
        int ok=fread(launch,1,sizeof(launch),file)==sizeof(launch) && !memcmp(launch,"NBL1",4);fclose(file);
        if(!ok)return ERROR_INVALID_DATA;memcpy(&version,launch+4,4);
        if(version!=2 && version!=3)return ERROR_INVALID_DATA;
    } else return ERROR_FILE_NOT_FOUND;
    swprintf(path,32768,L"%ls\\.ntbox\\processes.bin",context[2]);
    DWORD attributes=GetFileAttributesW(path);
    if(attributes==INVALID_FILE_ATTRIBUTES) {
        DWORD error=GetLastError();
        return error;
    }
    if(attributes&FILE_ATTRIBUTE_REPARSE_POINT)return ERROR_INVALID_DATA;
    file=_wfopen(path,L"rb");if(!file)return ERROR_ACCESS_DENIED;
    int ok=fread(policy,1,sizeof(policy),file)==sizeof(policy) && fgetc(file)==EOF;fclose(file);
    uint32_t revision,flags;memcpy(&revision,policy+4,4);memcpy(&flags,policy+8,4);
    if(!ok || !version || memcmp(policy,"NBP1",4) || revision!=1 || (flags&~7u) || memcmp(policy+12,launch+8,32))return ERROR_INVALID_DATA;
    if(nb_capture && flags)return ERROR_NOT_SUPPORTED;
    process_flags=flags;return 0;
}

typedef struct attribute_copy {
    struct attribute_copy *next;
    LPPROC_THREAD_ATTRIBUTE_LIST list;
    const void *source;
    SIZE_T source_size;
    ULONGLONG value[2];
} attribute_copy;
static attribute_copy *attribute_copies;
static SRWLOCK attribute_lock=SRWLOCK_INIT;
static void refresh_copy(attribute_copy *copy) {
    memset(copy->value,0,sizeof(copy->value));memcpy(copy->value,copy->source,copy->source_size);
    if(!(copy->value[0]&(3ull<<60)))copy->value[0]|=1ull<<60;
}
static void refresh_attributes(DWORD flags,LPSTARTUPINFOW startup) {
    if(!(process_flags&4) || !(flags&EXTENDED_STARTUPINFO_PRESENT) || !startup || startup->cb!=sizeof(STARTUPINFOEXW))return;
    LPPROC_THREAD_ATTRIBUTE_LIST list=((STARTUPINFOEXW*)startup)->lpAttributeList;
    AcquireSRWLockExclusive(&attribute_lock);
    for(attribute_copy *copy=attribute_copies;copy;copy=copy->next)if(copy->list==list)refresh_copy(copy);
    ReleaseSRWLockExclusive(&attribute_lock);
}
static BOOL WINAPI update_attribute(LPPROC_THREAD_ATTRIBUTE_LIST list,DWORD flags,DWORD_PTR attribute,
    PVOID value,SIZE_T size,PVOID previous,PSIZE_T returned) {
    typedef BOOL (WINAPI *fn)(LPPROC_THREAD_ATTRIBUTE_LIST,DWORD,DWORD_PTR,PVOID,SIZE_T,PVOID,PSIZE_T);
    fn original=(fn)(void*)nb_registry_trampoline((FARPROC)(void*)UpdateProcThreadAttribute);
    if(attribute!=PROC_THREAD_ATTRIBUTE_MITIGATION_POLICY || !value || (size!=4 && size!=8 && size!=16))
        return original(list,flags,attribute,value,size,previous,returned);
    attribute_copy *copy=calloc(1,sizeof(*copy));
    if(!copy){SetLastError(ERROR_NOT_ENOUGH_MEMORY);return FALSE;}
    copy->list=list;copy->source=value;copy->source_size=size;refresh_copy(copy);
    AcquireSRWLockExclusive(&attribute_lock);
    BOOL ok=original(list,flags,attribute,copy->value,size==4?8:size,previous,returned);DWORD error=GetLastError();
    if(ok) {
        attribute_copy **link=&attribute_copies;
        while(*link) {
            attribute_copy *old=*link;
            if(old->list==list){*link=old->next;free(old);}else link=&old->next;
        }
        copy->next=attribute_copies;attribute_copies=copy;
    } else free(copy);
    ReleaseSRWLockExclusive(&attribute_lock);SetLastError(error);return ok;
}
static VOID WINAPI delete_attributes(LPPROC_THREAD_ATTRIBUTE_LIST list) {
    typedef VOID (WINAPI *fn)(LPPROC_THREAD_ATTRIBUTE_LIST);
    fn original=(fn)(void*)nb_registry_trampoline((FARPROC)(void*)DeleteProcThreadAttributeList);
    AcquireSRWLockExclusive(&attribute_lock);original(list);DWORD error=GetLastError();
    attribute_copy **link=&attribute_copies;
    while(*link) {
        attribute_copy *copy=*link;
        if(copy->list==list){*link=copy->next;free(copy);}else link=&copy->next;
    }
    ReleaseSRWLockExclusive(&attribute_lock);SetLastError(error);
}

static void trace_process(DWORD child,DWORD flags,int as_user,int bootstrap,unsigned status) {
    DWORD error=GetLastError();wchar_t enabled[2];
    if(GetEnvironmentVariableW(L"NTBOX_PROXY_TRACE",enabled,2)==1 && enabled[0]==L'1') {
        char line[200];DWORD done;
        int n=snprintf(line,sizeof(line),"ntbox-process pid=%lu child=%lu flags=%lx as_user=%d bootstrap=%d status=%u\n",GetCurrentProcessId(),child,flags,as_user,bootstrap,status);
        WriteFile(GetStdHandle(STD_ERROR_HANDLE),line,(DWORD)n,&done,NULL);
    }
    SetLastError(error);
}
static int protected_entry(const wchar_t *entry) {
    for(unsigned i=0;i<7;i++) {
        size_t n=wcslen(protected_names[i]);
        if(!_wcsnicmp(entry,protected_names[i],n) && entry[n]=='=') return 1;
    }
    return !_wcsnicmp(entry,L"NTBOX_RUNTIME_ACTIVE=",21);
}
static int compare_entry(const void *a,const void *b) {
    int result=CompareStringOrdinal(*(const wchar_t *const*)a,-1,*(const wchar_t *const*)b,-1,TRUE);
    return result==CSTR_LESS_THAN?-1:result==CSTR_GREATER_THAN?1:0;
}
static wchar_t *wide(const char *text) {
    if(!text) return NULL;
    int count=MultiByteToWideChar(CP_ACP,0,text,-1,NULL,0);
    if(!count) return NULL;
    wchar_t *out=malloc((size_t)count*2);
    if(out && !MultiByteToWideChar(CP_ACP,0,text,-1,out,count)) { free(out); return NULL; }
    return out;
}
static unsigned environment(LPVOID input,DWORD flags,wchar_t **result) {
    wchar_t *source=input,*inherited=NULL,*converted=NULL;
    if(!input) { inherited=GetEnvironmentStringsW(); source=inherited; }
    else if(!(flags&CREATE_UNICODE_ENVIRONMENT)) {
        const char *bytes=input; size_t n=0;
        while(n+1<ENV_LIMIT && (bytes[n] || bytes[n+1])) n++;
        if(n+1>=ENV_LIMIT) return ERROR_BAD_ENVIRONMENT;
        int count=MultiByteToWideChar(CP_ACP,0,bytes,(int)n+2,NULL,0);
        if(!count) return ERROR_BAD_ENVIRONMENT;
        converted=malloc((size_t)count*2);
        if(!converted) return ERROR_NOT_ENOUGH_MEMORY;
        if(!MultiByteToWideChar(CP_ACP,0,bytes,(int)n+2,converted,count)) { free(converted); return ERROR_BAD_ENVIRONMENT; }
        source=converted;
    }
    if(!source) return ERROR_BAD_ENVIRONMENT;
    wchar_t *storage=calloc(ENV_LIMIT,sizeof(wchar_t));
    wchar_t **entries=calloc(ENV_LIMIT/2,sizeof(wchar_t*));
    unsigned st=0; size_t used=0,count=0,offset=0;
    if(!storage || !entries) st=ERROR_NOT_ENOUGH_MEMORY;
    while(!st && source[offset]) {
        size_t n=0;
        while(offset+n<ENV_LIMIT && source[offset+n]) n++;
        if(offset+n>=ENV_LIMIT) { st=ERROR_BAD_ENVIRONMENT; break; }
        if(!protected_entry(source+offset)) {
            if(used+n+1>=ENV_LIMIT || count>=ENV_LIMIT/2) { st=ERROR_BAD_ENVIRONMENT; break; }
            entries[count++]=storage+used; memcpy(storage+used,source+offset,(n+1)*2); used+=n+1;
        }
        offset+=n+1;
        if(offset>=ENV_LIMIT) st=ERROR_BAD_ENVIRONMENT;
    }
    for(unsigned i=0;i<7 && !st;i++) {
        if(i>=5 && !context[i][0]) continue;
        size_t n=wcslen(protected_names[i]),v=wcslen(context[i]);
        if(used+n+v+2>=ENV_LIMIT || count>=ENV_LIMIT/2) { st=ERROR_BAD_ENVIRONMENT; break; }
        entries[count++]=storage+used; memcpy(storage+used,protected_names[i],n*2);
        storage[used+n]='='; memcpy(storage+used+n+1,context[i],(v+1)*2); used+=n+v+2;
    }
    wchar_t *out=NULL;
    if(!st) {
        qsort(entries,count,sizeof(*entries),compare_entry);
        out=calloc(used+1,sizeof(wchar_t));
        if(!out) st=ERROR_NOT_ENOUGH_MEMORY;
        else { size_t pos=0; for(size_t i=0;i<count;i++) { size_t n=wcslen(entries[i])+1; memcpy(out+pos,entries[i],n*2); pos+=n; } }
    }
    if(inherited) FreeEnvironmentStringsW(inherited);
    free(converted); free(storage); free(entries);
    if(!st) *result=out;
    return st;
}
static BOOL create_common(HANDLE token,int as_user,LPCWSTR app,LPWSTR command,LPSECURITY_ATTRIBUTES pa,LPSECURITY_ATTRIBUTES ta,
    BOOL inherit,DWORD flags,LPVOID env,LPCWSTR cwd,LPSTARTUPINFOW startup,LPPROCESS_INFORMATION result) {
    refresh_attributes(flags,startup);
    if((process_flags&1) || ((process_flags&2) && as_user && token && IsTokenRestricted(token)))
        return as_user?CreateProcessAsUserW(token,app,command,pa,ta,inherit,flags,env,cwd,startup,result):
            CreateProcessW(app,command,pa,ta,inherit,flags,env,cwd,startup,result);
    DWORD startup_size=(flags&EXTENDED_STARTUPINFO_PRESENT)?sizeof(STARTUPINFOEXW):sizeof(STARTUPINFOW);
    if(!result || !startup || startup->cb!=startup_size) { SetLastError(ERROR_INVALID_PARAMETER); return FALSE; }
    memset(result,0,sizeof(*result));
    /* Unsupported launch modes are rejected before any child is created. */
    if(flags&(DEBUG_PROCESS|DEBUG_ONLY_THIS_PROCESS|CREATE_BREAKAWAY_FROM_JOB|
        CREATE_PROTECTED_PROCESS|CREATE_SECURE_PROCESS)) { SetLastError(ERROR_NOT_SUPPORTED); return FALSE; }
    wchar_t *merged=NULL; unsigned st=environment(env,flags,&merged);
    if(st) { SetLastError(st); return FALSE; }
    PROCESS_INFORMATION pi={0};
    DWORD child_flags=flags|CREATE_SUSPENDED|CREATE_UNICODE_ENVIRONMENT;
    BOOL ok=as_user?CreateProcessAsUserW(token,app,command,pa,ta,inherit,child_flags,merged,cwd,startup,&pi):
        CreateProcessW(app,command,pa,ta,inherit,child_flags,merged,cwd,startup,&pi);
    DWORD error=GetLastError(); free(merged);
    if(!ok) { trace_process(0,flags,as_user,0,error);SetLastError(error); return FALSE; }
    /* Explicit entry-proxy mode: the exact same EXE initializes itself on its
     * entry thread. Do not inject remote threads into a sandboxed child. Other
     * executables retain the normal fail-closed injection path. */
    wchar_t child_path[32768]; DWORD child_size=32768;
    int self_bootstrap=context[5][0] && QueryFullProcessImageNameW(pi.hProcess,0,child_path,&child_size) &&
        !_wcsicmp(context[5],child_path);
    st=self_bootstrap?0:nb_inject(&pi,runtime_path);
    trace_process(pi.dwProcessId,flags,as_user,self_bootstrap,st);
    if(!st && !(flags&CREATE_SUSPENDED) && ResumeThread(pi.hThread)==(DWORD)-1) st=GetLastError();
    if(st) {
        TerminateProcess(pi.hProcess,st); WaitForSingleObject(pi.hProcess,5000);
        CloseHandle(pi.hThread); CloseHandle(pi.hProcess); SetLastError(st); return FALSE;
    }
    *result=pi; SetLastError(error); return TRUE;
}
static BOOL WINAPI create_w(LPCWSTR app,LPWSTR command,LPSECURITY_ATTRIBUTES pa,LPSECURITY_ATTRIBUTES ta,
    BOOL inherit,DWORD flags,LPVOID env,LPCWSTR cwd,LPSTARTUPINFOW startup,LPPROCESS_INFORMATION result) {
    return create_common(NULL,0,app,command,pa,ta,inherit,flags,env,cwd,startup,result);
}
static BOOL WINAPI create_as_user_w(HANDLE token,LPCWSTR app,LPWSTR command,LPSECURITY_ATTRIBUTES pa,LPSECURITY_ATTRIBUTES ta,
    BOOL inherit,DWORD flags,LPVOID env,LPCWSTR cwd,LPSTARTUPINFOW startup,LPPROCESS_INFORMATION result) {
    return create_common(token,1,app,command,pa,ta,inherit,flags,env,cwd,startup,result);
}
static BOOL WINAPI create_a(LPCSTR app,LPSTR command,LPSECURITY_ATTRIBUTES pa,LPSECURITY_ATTRIBUTES ta,
    BOOL inherit,DWORD flags,LPVOID env,LPCSTR cwd,LPSTARTUPINFOA startup,LPPROCESS_INFORMATION result) {
    DWORD startup_size=(flags&EXTENDED_STARTUPINFO_PRESENT)?sizeof(STARTUPINFOEXA):sizeof(STARTUPINFOA);
    if(!startup || startup->cb!=startup_size) { SetLastError(ERROR_INVALID_PARAMETER); return FALSE; }
    wchar_t *wa=wide(app),*wc=wide(command),*wd=wide(cwd),*desktop=wide(startup->lpDesktop),*title=wide(startup->lpTitle);
    unsigned st=ERROR_NOT_ENOUGH_MEMORY; BOOL ok=FALSE;
    if((!app || wa) && (!command || wc) && (!cwd || wd) && (!startup->lpDesktop || desktop) && (!startup->lpTitle || title)) {
        STARTUPINFOEXW si={0}; memcpy(&si.StartupInfo,startup,sizeof(si.StartupInfo));
        si.StartupInfo.cb=(flags&EXTENDED_STARTUPINFO_PRESENT)?sizeof(si):sizeof(si.StartupInfo);
        if(flags&EXTENDED_STARTUPINFO_PRESENT) si.lpAttributeList=((STARTUPINFOEXA*)startup)->lpAttributeList;
        si.StartupInfo.lpDesktop=desktop; si.StartupInfo.lpTitle=title; si.StartupInfo.lpReserved=NULL;
        if(startup->lpReserved) st=ERROR_NOT_SUPPORTED;
        else { ok=create_w(wa,wc,pa,ta,inherit,flags,env,wd,&si.StartupInfo,result); st=GetLastError(); }
    }
    free(wa); free(wc); free(wd); free(desktop); free(title); SetLastError(st); return ok;
}
static nb_binding bindings[]={
    {"CreateProcessW",L"kernel32.dll",create_w,NULL},
    {"CreateProcessA",L"kernel32.dll",create_a,NULL},
    {"CreateProcessAsUserW",L"advapi32.dll",create_as_user_w,NULL},
    {"UpdateProcThreadAttribute",L"kernel32.dll",update_attribute,NULL},
    {"DeleteProcThreadAttributeList",L"kernel32.dll",delete_attributes,NULL}
};
nb_binding *nb_process_bindings(unsigned *count) { *count=(process_flags&4)?5:3; return bindings; }
unsigned nb_process_initialize(void) {
    for(unsigned i=0;i<7;i++) {
        DWORD n=GetEnvironmentVariableW(protected_names[i],context[i],32768);
        if((!n && i<5 && (!nb_capture || i==2 || i==4)) || n>=32768) return ERROR_BAD_ENVIRONMENT;
    }
    unsigned policy_status=load_process_policy();if(policy_status)return policy_status;
    HMODULE self;
    if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        (LPCWSTR)(uintptr_t)nb_process_initialize,&self)) return GetLastError();
    DWORD n=GetModuleFileNameW(self,runtime_path,32768);
    return n && n<32768?0:ERROR_FILENAME_EXCED_RANGE;
}
