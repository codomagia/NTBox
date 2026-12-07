#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include <string.h>
#include "file_bridge.h"
#include "file_trace.h"
#include "files_original.h"

typedef struct { wchar_t *wide,*mapped; } ansi_path;
static UINT codepage(void) { return AreFileApisANSI()?CP_ACP:CP_OEMCP; }
static void release(ansi_path *p) {
    if(p->wide) HeapFree(GetProcessHeap(),0,p->wide);
    if(p->mapped) HeapFree(GetProcessHeap(),0,p->mapped);
}
static unsigned prepare(LPCSTR input,ansi_path *p) {
    if(!input) return 0;
    int n=MultiByteToWideChar(codepage(),0,input,-1,NULL,0);
    if(!n) return nb_capture?0:GetLastError();
    p->wide=HeapAlloc(GetProcessHeap(),0,(size_t)n*sizeof(wchar_t));
    if(!p->wide) return nb_capture?0:ERROR_NOT_ENOUGH_MEMORY;
    if(!MultiByteToWideChar(codepage(),0,input,-1,p->wide,n)) {
        unsigned error=GetLastError(); HeapFree(GetProcessHeap(),0,p->wide); p->wide=NULL;
        return nb_capture?0:error;
    }
    return nb_file_translate(p->wide,&p->mapped);
}

/* Unmapped calls keep the original A entry point and output semantics. Mapped
 * paths use W so relocation into a Unicode directory never loses characters. */
#define ONE(ret,base,params,wargs,aargs,fail) \
static ret WINAPI hook_##base##A params { \
    DWORD saved=GetLastError(); ansi_path value={0}; unsigned st=prepare(path,&value); \
    nb_file_event *event=nb_file_trace_begin(#base "A",value.wide,value.mapped,NULL,NULL); \
    if(st) { nb_file_trace_end(event,0,st,st,0,1); release(&value); SetLastError(st); return fail; } \
    LPCWSTR p=value.mapped; SetLastError(saved); \
    ret result=p?base##W wargs:base##A aargs; saved=GetLastError(); \
    nb_file_trace_end(event,result!=fail,result==fail?saved:0,saved,0,0); \
    release(&value); SetLastError(saved); return result; }

ONE(HANDLE,CreateFile,(LPCSTR path,DWORD access,DWORD share,LPSECURITY_ATTRIBUTES sa,DWORD disposition,DWORD flags,HANDLE template),
    (p,access,share,sa,disposition,flags,template),(path,access,share,sa,disposition,flags,template),INVALID_HANDLE_VALUE)
ONE(DWORD,GetFileAttributes,(LPCSTR path),(p),(path),INVALID_FILE_ATTRIBUTES)
ONE(BOOL,GetFileAttributesEx,(LPCSTR path,GET_FILEEX_INFO_LEVELS level,LPVOID data),(p,level,data),(path,level,data),FALSE)
ONE(BOOL,SetFileAttributes,(LPCSTR path,DWORD attributes),(p,attributes),(path,attributes),FALSE)
ONE(BOOL,DeleteFile,(LPCSTR path),(p),(path),FALSE)
ONE(BOOL,CreateDirectory,(LPCSTR path,LPSECURITY_ATTRIBUTES sa),(p,sa),(path,sa),FALSE)
ONE(BOOL,RemoveDirectory,(LPCSTR path),(p),(path),FALSE)

#define TWO(base,params,wargs,aargs,delay) \
static BOOL WINAPI hook_##base##A params { \
    DWORD saved=GetLastError(); ansi_path a={0},b={0}; unsigned st=prepare(from,&a); \
    if(!st) st=prepare(to,&b); \
    int mapped=a.mapped || b.mapped; \
    if(!st && mapped && (delay)) st=ERROR_NOT_SUPPORTED; \
    nb_file_event *event=nb_file_trace_begin(#base "A",a.wide,a.mapped,b.wide,b.mapped); \
    BOOL result=FALSE; LPCWSTR p=a.mapped?a.mapped:a.wide,q=b.mapped?b.mapped:b.wide; \
    if(!st) { SetLastError(saved); result=mapped?base##W wargs:base##A aargs; saved=GetLastError(); } \
    nb_file_trace_end(event,result,result?0:st?st:saved,st?st:saved,0,st!=0); \
    release(&a); release(&b); SetLastError(st?st:saved); return result; }

TWO(MoveFile,(LPCSTR from,LPCSTR to),(p,q),(from,to),0)
TWO(MoveFileEx,(LPCSTR from,LPCSTR to,DWORD flags),(p,q,flags),(from,to,flags),flags&MOVEFILE_DELAY_UNTIL_REBOOT)
TWO(CopyFile,(LPCSTR from,LPCSTR to,BOOL fail_if_exists),(p,q,fail_if_exists),(from,to,fail_if_exists),0)

static int find_data(const WIN32_FIND_DATAW *in,WIN32_FIND_DATAA *out) {
    memcpy(out,in,offsetof(WIN32_FIND_DATAA,cFileName));
    /* Match native FindFirst/FindNext A output (ACP, including OEM input mode).
     * Controlled fixtures compare this with direct Windows enumeration. */
    return WideCharToMultiByte(CP_ACP,0,in->cFileName,-1,out->cFileName,MAX_PATH,NULL,NULL) &&
           WideCharToMultiByte(CP_ACP,0,in->cAlternateFileName,-1,out->cAlternateFileName,14,NULL,NULL);
}
static HANDLE find(LPCSTR path,FINDEX_INFO_LEVELS level,LPVOID data,FINDEX_SEARCH_OPS search,LPVOID filter,DWORD flags,int extended) {
    DWORD saved=GetLastError(); ansi_path value={0}; unsigned st=prepare(path,&value);
    nb_file_event *event=nb_file_trace_begin(extended?"FindFirstFileExA":"FindFirstFileA",value.wide,value.mapped,NULL,NULL);
    if(st) { nb_file_trace_end(event,0,st,st,0,1); release(&value); SetLastError(st); return INVALID_HANDLE_VALUE; }
    HANDLE result; SetLastError(saved);
    if(!value.mapped) result=extended?FindFirstFileExA(path,level,data,search,filter,flags):FindFirstFileA(path,data);
    else {
        WIN32_FIND_DATAW wide={0};
        result=extended?FindFirstFileExW(value.mapped,level,&wide,search,filter,flags):FindFirstFileW(value.mapped,&wide);
        if(result!=INVALID_HANDLE_VALUE && !find_data(&wide,data)) {
            saved=GetLastError(); FindClose(result); result=INVALID_HANDLE_VALUE; SetLastError(saved);
        }
    }
    saved=GetLastError(); nb_file_trace_end(event,result!=INVALID_HANDLE_VALUE,result==INVALID_HANDLE_VALUE?saved:0,saved,0,0);
    release(&value); SetLastError(saved); return result;
}
static HANDLE WINAPI hook_FindFirstFileA(LPCSTR path,LPWIN32_FIND_DATAA data) {
    return find(path,FindExInfoStandard,data,FindExSearchNameMatch,NULL,0,0);
}
static HANDLE WINAPI hook_FindFirstFileExA(LPCSTR path,FINDEX_INFO_LEVELS level,LPVOID data,FINDEX_SEARCH_OPS search,LPVOID filter,DWORD flags) {
    return find(path,level,data,search,filter,flags,1);
}

#define B(name) {#name,L"kernel32.dll",hook_##name,NULL}
static nb_binding bindings[]={B(CreateFileA),B(GetFileAttributesA),B(GetFileAttributesExA),B(SetFileAttributesA),
    B(DeleteFileA),B(CreateDirectoryA),B(RemoveDirectoryA),B(MoveFileA),B(MoveFileExA),B(CopyFileA),
    B(FindFirstFileA),B(FindFirstFileExA)};
nb_binding *nb_ansi_file_bindings(unsigned *n) { *n=sizeof(bindings)/sizeof(*bindings); return bindings; }
