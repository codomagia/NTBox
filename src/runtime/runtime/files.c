#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <wchar.h>
#include "hooks.h"
#include "file_bridge.h"
#include "file_trace.h"
#include "files_original.h"

typedef struct { wchar_t source[1024],target[1024]; } file_rule;
static file_rule rules[32];
static unsigned count;
static wchar_t root[32768],match_root[32768];
static DWORD short_path_slot=TLS_OUT_OF_INDEXES;
static int resolving_short_path(void) {
    if(short_path_slot==TLS_OUT_OF_INDEXES) return 0;
    DWORD saved=GetLastError();
    int resolving=TlsGetValue(short_path_slot)!=NULL;
    SetLastError(saved);
    return resolving;
}

/* Expand only the existing prefix containing a DOS alias. The remainder
 * may describe files or directories that exist only in the portable data. */
static void expand_short_prefix(wchar_t *path,DWORD capacity) {
    wchar_t *alias=wcsrchr(path,L'~');
    if(!alias || !TlsSetValue(short_path_slot,(LPVOID)1)) return;
    wchar_t *expanded=HeapAlloc(GetProcessHeap(),0,capacity*sizeof(wchar_t));
    if(expanded) {
        while(alias) {
            wchar_t *end=wcschr(alias,L'\\');
            if(!end) end=path+wcslen(path);
            wchar_t separator=*end;
            *end=0;
            DWORD length=GetLongPathNameW(path,expanded,capacity);
            *end=separator;
            if(length && length<capacity && length+wcslen(end)<capacity) {
                wcscat(expanded,end);
                wcscpy(path,expanded);
                break;
            }
            /* A later alias-like component may be missing on the host. */
            while(alias>path && alias[-1]!=L'\\') alias--;
            wchar_t *previous=alias;
            alias=NULL;
            while(previous>path) {
                if(*--previous==L'~') { alias=previous; break; }
            }
        }
        HeapFree(GetProcessHeap(),0,expanded);
    }
    TlsSetValue(short_path_slot,NULL);
}

static int inside(const wchar_t *path,const wchar_t *prefix) {
    size_t n=wcslen(prefix);
    return !_wcsnicmp(path,prefix,n) && (!path[n] || prefix[n-1]=='\\' || path[n]=='\\');
}
/* Caller owns only *mapped. A single substitution avoids redirect recursion.
 * Native handles remain real Windows handles: Read/Write/FindNext need no adapter. */
unsigned nb_file_translate(LPCWSTR input,wchar_t **mapped) {
    *mapped=NULL;
    if(nb_capture || !input || !count || resolving_short_path()) return 0;
    if(!wcsncmp(input,L"\\\\.\\",4)) return 0;
    wchar_t *full=HeapAlloc(GetProcessHeap(),0,65536);
    if(!full) return ERROR_NOT_ENOUGH_MEMORY;
    LPCWSTR name=input; wchar_t *ordinary=NULL;
    if(!_wcsnicmp(input,L"\\\\?\\UNC\\",8)) {
        size_t len=wcslen(input+8);
        if(len>32765) { HeapFree(GetProcessHeap(),0,full); return ERROR_FILENAME_EXCED_RANGE; }
        ordinary=HeapAlloc(GetProcessHeap(),0,(len+3)*sizeof(wchar_t));
        if(!ordinary) { HeapFree(GetProcessHeap(),0,full); return ERROR_NOT_ENOUGH_MEMORY; }
        ordinary[0]=ordinary[1]='\\'; wcscpy(ordinary+2,input+8); name=ordinary;
    } else if(!wcsncmp(input,L"\\\\?\\",4)) {
        if(wcslen(input)<7 || input[5]!=':' || input[6]!='\\') { HeapFree(GetProcessHeap(),0,full); return 0; }
        name=input+4;
    }
    DWORD n=GetFullPathNameW(name,32768,full,NULL),error=GetLastError();
    if(ordinary) HeapFree(GetProcessHeap(),0,ordinary);
    if(!n || n>=32768) { unsigned e=n?ERROR_FILENAME_EXCED_RANGE:error; HeapFree(GetProcessHeap(),0,full); return e; }
    expand_short_prefix(full,32768);
    if(inside(full,match_root)) { HeapFree(GetProcessHeap(),0,full); return 0; }
    const file_rule *best=NULL;
    for(unsigned i=0;i<count;i++) if(inside(full,rules[i].source) &&
        (!best || wcslen(rules[i].source)>wcslen(best->source))) best=&rules[i];
    if(!best) { HeapFree(GetProcessHeap(),0,full); return 0; }
    const wchar_t *tail=full+wcslen(best->source);
    while(*tail=='\\') tail++;
    size_t length=wcslen(root)+1+wcslen(best->target)+(*tail?1+wcslen(tail):0);
    wchar_t *out=NULL;
    if(length<32768) out=HeapAlloc(GetProcessHeap(),0,(length+1)*sizeof(wchar_t));
    if(!out) { HeapFree(GetProcessHeap(),0,full); return length>=32768?ERROR_FILENAME_EXCED_RANGE:ERROR_NOT_ENOUGH_MEMORY; }
    wcscpy(out,root); wcscat(out,L"\\"); wcscat(out,best->target);
    if(*tail) { wcscat(out,L"\\"); wcscat(out,tail); }
    HeapFree(GetProcessHeap(),0,full); *mapped=out; return 0;
}

/* Preserve LastError across allocation cleanup, including successful calls. */
#define ONE(ret,name,params,args,fail) \
static ret WINAPI hook_##name params { \
    DWORD saved=GetLastError(); wchar_t *mapped=NULL; unsigned st=nb_file_translate(path,&mapped); \
    nb_file_event *event=nb_file_trace_begin(#name,path,mapped,NULL,NULL); \
    if(st) { nb_file_trace_end(event,0,st,st,0,1); SetLastError(st); return fail; } \
    LPCWSTR p=mapped?mapped:path; SetLastError(saved); ret result=name args; saved=GetLastError(); \
    nb_file_trace_end(event,result!=fail,result==fail?saved:0,saved,0,0); \
    if(mapped) HeapFree(GetProcessHeap(),0,mapped); SetLastError(saved); return result; }

ONE(HANDLE,CreateFileW,(LPCWSTR path,DWORD access,DWORD share,LPSECURITY_ATTRIBUTES sa,DWORD disposition,DWORD flags,HANDLE template),
    (p,access,share,sa,disposition,flags,template),INVALID_HANDLE_VALUE)
ONE(DWORD,GetFileAttributesW,(LPCWSTR path),(p),INVALID_FILE_ATTRIBUTES)
ONE(BOOL,GetFileAttributesExW,(LPCWSTR path,GET_FILEEX_INFO_LEVELS level,LPVOID data),(p,level,data),FALSE)
ONE(BOOL,SetFileAttributesW,(LPCWSTR path,DWORD attributes),(p,attributes),FALSE)
ONE(BOOL,DeleteFileW,(LPCWSTR path),(p),FALSE)
ONE(BOOL,CreateDirectoryW,(LPCWSTR path,LPSECURITY_ATTRIBUTES sa),(p,sa),FALSE)
ONE(BOOL,RemoveDirectoryW,(LPCWSTR path),(p),FALSE)
ONE(UINT,GetTempFileNameW,(LPCWSTR path,LPCWSTR prefix,UINT unique,LPWSTR output),
    (p,prefix,unique,output),0)
ONE(HANDLE,FindFirstFileW,(LPCWSTR path,LPWIN32_FIND_DATAW data),(p,data),INVALID_HANDLE_VALUE)
ONE(HANDLE,FindFirstFileExW,(LPCWSTR path,FINDEX_INFO_LEVELS level,LPVOID data,FINDEX_SEARCH_OPS search,LPVOID filter,DWORD flags),
    (p,level,data,search,filter,flags),INVALID_HANDLE_VALUE)

#define TWO(name,params,args) \
static BOOL WINAPI hook_##name params { \
    DWORD saved=GetLastError(); wchar_t *a=NULL,*b=NULL; unsigned st=nb_file_translate(from,&a); \
    if(!st) st=nb_file_translate(to,&b); \
    nb_file_event *event=nb_file_trace_begin(#name,from,a,to,b); \
    if(st) { nb_file_trace_end(event,0,st,st,0,1); if(a) HeapFree(GetProcessHeap(),0,a); SetLastError(st); return FALSE; } \
    LPCWSTR p=a?a:from,q=b?b:to; SetLastError(saved); BOOL result=name args; saved=GetLastError(); \
    nb_file_trace_end(event,result,result?0:saved,saved,0,0); \
    if(a) HeapFree(GetProcessHeap(),0,a); if(b) HeapFree(GetProcessHeap(),0,b); SetLastError(saved); return result; }

TWO(MoveFileW,(LPCWSTR from,LPCWSTR to),(p,q))
TWO(CopyFileW,(LPCWSTR from,LPCWSTR to,BOOL fail_if_exists),(p,q,fail_if_exists))
static BOOL WINAPI hook_MoveFileExW(LPCWSTR from,LPCWSTR to,DWORD flags) {
    DWORD saved=GetLastError(); wchar_t *a=NULL,*b=NULL; unsigned st=nb_file_translate(from,&a);
    if(!st) st=nb_file_translate(to,&b);
    if(!st && (a || b) && (flags&MOVEFILE_DELAY_UNTIL_REBOOT)) st=ERROR_NOT_SUPPORTED;
    nb_file_event *event=nb_file_trace_begin("MoveFileExW",from,a,to,b);
    BOOL result=FALSE;
    if(!st) { SetLastError(saved); result=MoveFileExW(a?a:from,b?b:to,flags); saved=GetLastError(); }
    nb_file_trace_end(event,result,result?0:st?st:saved,st?st:saved,0,st!=0);
    if(a) HeapFree(GetProcessHeap(),0,a);
    if(b) HeapFree(GetProcessHeap(),0,b);
    SetLastError(st?st:saved); return result;
}

#define B(name) {#name,L"kernel32.dll",hook_##name,NULL}
static nb_binding bindings[]={B(CreateFileW),B(GetFileAttributesW),B(GetFileAttributesExW),
    B(SetFileAttributesW),B(DeleteFileW),B(CreateDirectoryW),B(RemoveDirectoryW),
    B(FindFirstFileW),B(FindFirstFileExW),B(MoveFileW),B(MoveFileExW),B(CopyFileW),B(GetTempFileNameW)};
nb_binding *nb_file_bindings(unsigned *n) { *n=sizeof(bindings)/sizeof(*bindings); return bindings; }

unsigned nb_files_initialize(void) {
    DWORD n=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768);
    if(!n || n>=32768) return ERROR_INVALID_PARAMETER;
    for(wchar_t *p=root;*p;p++) if(*p=='/') *p='\\';
    while(n>3 && root[n-1]=='\\') root[--n]=0;
    if(nb_capture) return nb_file_trace_initialize(root);
    short_path_slot=TlsAlloc();
    if(short_path_slot==TLS_OUT_OF_INDEXES) return ERROR_NOT_ENOUGH_MEMORY;
    wcscpy(match_root,root);
    expand_short_prefix(match_root,32768);
    wchar_t *path=HeapAlloc(GetProcessHeap(),0,65536);
    if(!path) return ERROR_NOT_ENOUGH_MEMORY;
    if(n+22>=32768) { HeapFree(GetProcessHeap(),0,path); return ERROR_FILENAME_EXCED_RANGE; }
    wcscpy(path,root); wcscat(path,L"\\.ntbox\\redirects.bin");
    FILE *f=_wfopen(path,L"rb"); HeapFree(GetProcessHeap(),0,path);
    if(!f) return ERROR_FILE_NOT_FOUND;
    uint32_t h[2];
    int ok=fread(h,1,8,f)==8 && h[0]==0x3146424e && h[1]<=32;
    if(ok) { count=h[1]; ok=fread(rules,sizeof(*rules),count,f)==count && fgetc(f)==EOF; }
    fclose(f); if(!ok) return ERROR_INVALID_DATA;
    for(unsigned i=0;i<count;i++) {
        wchar_t *s=rules[i].source,*t=rules[i].target;
        if(!s[0] || s[1023] || !t[0] || t[1023]) return ERROR_INVALID_DATA;
        if(wcschr(s,L'%')) {
            wchar_t expanded[1024];
            DWORD length=ExpandEnvironmentStringsW(s,expanded,1024);
            if(!length || length>1024 || wcschr(expanded,L'%')) return ERROR_INVALID_DATA;
            wcscpy(s,expanded);
        }
        if(!((s[0] && s[1]==':' && s[2]=='\\') || (s[0]=='\\' && s[1]=='\\' && s[2] && s[2]!='?' && s[2]!='.')))
            return ERROR_INVALID_DATA;
        expand_short_prefix(s,1024);
        if(t[0]=='/' || t[0]=='\\' || wcschr(t,':')) return ERROR_INVALID_DATA;
        for(wchar_t *p=t;*p;p++) if(*p=='/') *p='\\';
        for(wchar_t *p=t;*p;) {
            wchar_t *end=wcschr(p,'\\'); size_t size=end?(size_t)(end-p):wcslen(p);
            if(!size || (size==2 && p[0]=='.' && p[1]=='.')) return ERROR_INVALID_DATA;
            p=end?end+1:p+size;
        }
    }
    return nb_file_trace_initialize(root);
}
