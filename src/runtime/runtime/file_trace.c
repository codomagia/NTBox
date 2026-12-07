#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <wchar.h>
#include "file_trace.h"
#include "hooks.h"

typedef struct {
    HANDLE output; SRWLOCK lock; unsigned mode,limit,bytes,sequence;
    int stopped; volatile LONG health,dropped; const char *kind; const wchar_t *prefix;
} trace_sink;
static trace_sink file_sink={.output=INVALID_HANDLE_VALUE,.kind="file",.prefix=L"files"};
static trace_sink com_sink={.output=INVALID_HANDLE_VALUE,.kind="com",.prefix=L"com"};
static trace_sink registry_sink={.output=INVALID_HANDLE_VALUE,.kind="registry",.prefix=L"registry"};
struct nb_file_event { char *data; size_t used,capacity; int valid,paths; trace_sink *sink; };
__declspec(dllexport) DWORD WINAPI NtboxFileTraceStatus(void) { return (DWORD)InterlockedCompareExchange(&file_sink.health,0,0); }
__declspec(dllexport) DWORD WINAPI NtboxFileTraceDropped(void) { return (DWORD)InterlockedCompareExchange(&file_sink.dropped,0,0); }
__declspec(dllexport) DWORD WINAPI NtboxRegistryTraceStatus(void) { return (DWORD)InterlockedCompareExchange(&registry_sink.health,0,0); }
__declspec(dllexport) DWORD WINAPI NtboxRegistryTraceDropped(void) { return (DWORD)InterlockedCompareExchange(&registry_sink.dropped,0,0); }
static void failure(trace_sink *sink,unsigned error) {
    InterlockedCompareExchange(&sink->health,(LONG)error,0);
    OutputDebugStringW(L"NTBox: diagnostics incomplete; inspect trace status/dropped exports.\n");
}
static void append(nb_file_event *e,const char *data,size_t size) {
    if(!e->valid) return;
    if(e->used+size+1>e->capacity) {
        size_t capacity=e->capacity;
        while(capacity<e->used+size+1 && capacity<2*1024*1024) capacity*=2;
        if(capacity<e->used+size+1) { e->valid=0; return; }
        char *p=HeapReAlloc(GetProcessHeap(),0,e->data,capacity);
        if(!p) { e->valid=0; return; }
        e->data=p; e->capacity=capacity;
    }
    memcpy(e->data+e->used,data,size); e->used+=size; e->data[e->used]=0;
}
static void literal(nb_file_event *e,const char *s) { append(e,s,strlen(s)); }
static void format(nb_file_event *e,const char *fmt,...) {
    char text[512]; va_list args; va_start(args,fmt); int n=vsnprintf(text,sizeof(text),fmt,args); va_end(args);
    if(n<0 || (size_t)n>=sizeof(text)) e->valid=0; else append(e,text,(size_t)n);
}
/* JSON ASCII is a UTF-8 subset. Escaping UTF-16 code units avoids lossy path
 * conversion, including non-ASCII filenames and control characters. */
static void string(nb_file_event *e,LPCWSTR text,int length) {
    if(!text) { literal(e,"null"); return; }
    size_t n=length<0?wcslen(text):(size_t)length;
    if(n>32767) { e->valid=0; return; }
    literal(e,"\"");
    for(size_t i=0;i<n;i++) {
        unsigned c=text[i];
        if(c=='"' || c=='\\') { char pair[2]={'\\',(char)c}; append(e,pair,2); }
        else if(c<32 || c>=127) format(e,"\\u%04x",c);
        else { char ch=(char)c; append(e,&ch,1); }
    }
    literal(e,"\"");
}
static nb_file_event *begin(const char *api,trace_sink *sink) {
    if(!sink->mode || sink->output==INVALID_HANDLE_VALUE || InterlockedCompareExchange(&sink->health,0,0)) return NULL;
    DWORD saved=GetLastError();
    nb_file_event *e=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,sizeof(*e));
    if(e) { e->sink=sink; e->paths=sink==&file_sink; e->capacity=512; e->data=HeapAlloc(GetProcessHeap(),0,e->capacity); e->valid=e->data!=NULL; }
    if(!e || !e->valid) {
        if(e) HeapFree(GetProcessHeap(),0,e);
        InterlockedIncrement(&sink->dropped); failure(sink,ERROR_NOT_ENOUGH_MEMORY); SetLastError(saved); return NULL;
    }
    FILETIME time; GetSystemTimeAsFileTime(&time);
    unsigned long long stamp=((unsigned long long)time.dwHighDateTime<<32)|time.dwLowDateTime;
    format(e,"{\"version\":1,\"event\":\"%s\",\"time_utc_100ns\":%llu,\"pid\":%lu,\"tid\":%lu,\"api\":\"%s\",",
        sink->kind,stamp,GetCurrentProcessId(),GetCurrentThreadId(),api);
    format(e,"\"mode\":\"%s\",",nb_capture?"capture":"portable");
    SetLastError(saved); return e;
}
static void path(nb_file_event *e,LPCWSTR requested,LPCWSTR mapped) {
    literal(e,"{\"requested\":"); string(e,requested,-1); literal(e,",\"resolved\":");
    wchar_t *full=NULL;
    if(!mapped && requested) {
        full=HeapAlloc(GetProcessHeap(),0,65536);
        if(full) { DWORD n=GetFullPathNameW(requested,32768,full,NULL); if(!n || n>=32768) { HeapFree(GetProcessHeap(),0,full); full=NULL; } }
    }
    string(e,mapped?mapped:full,-1); format(e,",\"route\":\"%s\"}",mapped?"redirect":"direct");
    if(full) HeapFree(GetProcessHeap(),0,full);
}
nb_file_event *nb_file_trace_begin(const char *api,LPCWSTR from,LPCWSTR mapped_from,LPCWSTR to,LPCWSTR mapped_to) {
    if(nb_registry_context_internal()) return NULL; /* Broker IPC is runtime work. */
    DWORD saved=GetLastError(); nb_file_event *e=begin(api,&file_sink);
    if(e) { literal(e,"\"paths\":["); path(e,from,mapped_from); if(to || mapped_to) { literal(e,","); path(e,to,mapped_to); } }
    SetLastError(saved); return e;
}
nb_file_event *nb_file_trace_begin_nt(const char *api,nb_attributes *attr,LPCWSTR mapped) {
    if(nb_registry_context_internal()) return NULL;
    DWORD saved=GetLastError(); nb_file_event *e=begin(api,&file_sink);
    if(e) {
        literal(e,"\"paths\":[");
        nb_unicode *name=attr && attr->Length==sizeof(*attr)?attr->ObjectName:NULL;
        int valid=name && name->Length%2==0 && name->Length<=name->MaximumLength && (!name->Length || name->Buffer);
        literal(e,"{\"requested\":"); string(e,valid?name->Buffer:NULL,valid?name->Length/2:0);
        literal(e,",\"resolved\":");
        if(mapped) string(e,mapped,-1);
        else if(valid && !attr->RootDirectory) string(e,name->Buffer,name->Length/2);
        else literal(e,"null");
        format(e,",\"route\":\"%s\",\"root_handle\":\"%p\",\"root_path\":",mapped?"redirect":"direct",
            attr && attr->Length==sizeof(*attr)?attr->RootDirectory:NULL);
        wchar_t *root=NULL;
        if(valid && attr->RootDirectory) {
            root=HeapAlloc(GetProcessHeap(),0,65536);
            if(root) { DWORD n=GetFinalPathNameByHandleW(attr->RootDirectory,root,32768,FILE_NAME_NORMALIZED|VOLUME_NAME_DOS);
                if(!n || n>=32768) { HeapFree(GetProcessHeap(),0,root); root=NULL; } }
        }
        string(e,root,-1); literal(e,"}"); if(root) HeapFree(GetProcessHeap(),0,root);
    }
    SetLastError(saved); return e;
}
static int write_record(trace_sink *sink,const char *text,DWORD size) {
    DWORD written=0;
    BOOL ok=WriteFile(sink->output,text,size,&written,NULL);
    if(ok && written==size) { sink->bytes+=size; return 1; }
    unsigned error=ok?ERROR_WRITE_FAULT:GetLastError(); LARGE_INTEGER position; position.QuadPart=sink->bytes;
    SetFilePointerEx(sink->output,position,NULL,FILE_BEGIN); SetEndOfFile(sink->output);
    failure(sink,error?error:ERROR_WRITE_FAULT); return 0;
}
void nb_file_trace_end(nb_file_event *e,int success,DWORD code,DWORD last_error,int native,int routing_error) {
    if(!e) return;
    DWORD saved=GetLastError(); trace_sink *sink=e->sink;
    if(sink->mode==1 && success) goto release;
    if(e->paths) literal(e,"],");
    AcquireSRWLockExclusive(&sink->lock);
    if(sink->stopped || InterlockedCompareExchange(&sink->health,0,0)) { InterlockedIncrement(&sink->dropped); goto unlock; }
    format(e,"\"sequence\":%u,\"result\":{\"domain\":\"%s\",\"success\":%s,\"code\":%lu},\"last_error\":%lu,\"phase\":\"%s\"}\n",
        ++sink->sequence,native==2?"hresult":native?"ntstatus":"win32",success?"true":"false",code,last_error,routing_error?"routing":"call");
    if(!e->valid) { InterlockedIncrement(&sink->dropped); failure(sink,ERROR_NOT_ENOUGH_MEMORY); goto unlock; }
    if(e->used+sink->bytes+128>sink->limit) {
        char marker[128]; int n=snprintf(marker,sizeof(marker),"{\"version\":1,\"event\":\"limit\",\"pid\":%lu,\"limit_bytes\":%u}\n",GetCurrentProcessId(),sink->limit);
        if(n>0 && sink->bytes+(unsigned)n<=sink->limit) write_record(sink,marker,(DWORD)n);
        sink->stopped=1; InterlockedIncrement(&sink->dropped); failure(sink,ERROR_BUFFER_OVERFLOW); goto unlock;
    }
    if(!write_record(sink,e->data,(DWORD)e->used)) InterlockedIncrement(&sink->dropped);
unlock:
    ReleaseSRWLockExclusive(&sink->lock);
release:
    HeapFree(GetProcessHeap(),0,e->data); HeapFree(GetProcessHeap(),0,e); SetLastError(saved);
}

static unsigned initialize_sink(LPCWSTR root,LPCWSTR plan_name,uint32_t magic,trace_sink *sink) {
    size_t n=wcslen(root); if(n+32>=32768) return ERROR_FILENAME_EXCED_RANGE;
    wchar_t *path=HeapAlloc(GetProcessHeap(),0,65536);
    if(!path) return ERROR_NOT_ENOUGH_MEMORY;
    wcscpy(path,root); wcscat(path,L"\\.ntbox\\"); wcscat(path,plan_name);
    HANDLE plan=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    if(plan==INVALID_HANDLE_VALUE) { unsigned error=GetLastError(); HeapFree(GetProcessHeap(),0,path); return error==ERROR_FILE_NOT_FOUND?0:error; }
    struct { uint32_t h[4]; wchar_t logs[1024]; } data; DWORD got=0; LARGE_INTEGER size;
    int ok=GetFileSizeEx(plan,&size) && size.QuadPart==sizeof(data) &&
        ReadFile(plan,&data,sizeof(data),&got,NULL) && got==sizeof(data);
    CloseHandle(plan);
    if(!ok || data.h[0]!=magic || data.h[1]>2 || data.h[2]<1024 || data.h[2]>256*1024*1024 || data.h[3] ||
        !data.logs[0] || data.logs[1023] || data.logs[0]=='/' || data.logs[0]=='\\' || wcschr(data.logs,':')) {
        HeapFree(GetProcessHeap(),0,path); return ERROR_INVALID_DATA;
    }
    for(wchar_t *p=data.logs;*p;p++) if(*p=='/') *p='\\';
    for(wchar_t *p=data.logs;*p;) {
        wchar_t *end=wcschr(p,'\\'); size_t len=end?(size_t)(end-p):wcslen(p);
        if(!len || (len==2 && p[0]=='.' && p[1]=='.')) { HeapFree(GetProcessHeap(),0,path); return ERROR_INVALID_DATA; }
        p=end?end+1:p+len;
    }
    sink->mode=data.h[1]; sink->limit=data.h[2];
    if(!sink->mode) { HeapFree(GetProcessHeap(),0,path); return 0; }
    if(n+1+wcslen(data.logs)+80>=32768) { HeapFree(GetProcessHeap(),0,path); return ERROR_FILENAME_EXCED_RANGE; }
    wcscpy(path,root); wcscat(path,L"\\"); wcscat(path,data.logs);
    for(wchar_t *p=path+n+1;;p++) if(*p=='\\' || !*p) {
        wchar_t ch=*p; *p=0;
        if(!CreateDirectoryW(path,NULL)) {
            unsigned error=GetLastError(); DWORD attrs=GetFileAttributesW(path);
            if(error!=ERROR_ALREADY_EXISTS || attrs==INVALID_FILE_ATTRIBUTES || !(attrs&FILE_ATTRIBUTE_DIRECTORY)) {
                HeapFree(GetProcessHeap(),0,path); failure(sink,error?error:ERROR_DIRECTORY); return 0;
            }
        }
        *p=ch; if(!ch) break;
    }
    FILETIME time; GetSystemTimeAsFileTime(&time); wchar_t suffix[80];
    swprintf(suffix,80,L"\\%ls-%lu-%08lx%08lx.jsonl",sink->prefix,GetCurrentProcessId(),time.dwHighDateTime,time.dwLowDateTime); wcscat(path,suffix);
    sink->output=CreateFileW(path,GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_DELETE,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    unsigned error=GetLastError(); HeapFree(GetProcessHeap(),0,path);
    if(sink->output==INVALID_HANDLE_VALUE) failure(sink,error);
    return 0;
}

unsigned nb_file_trace_initialize(LPCWSTR root) {
    unsigned st=initialize_sink(root,L"trace.bin",0x3154424e,&file_sink);
    if(!st) st=initialize_sink(root,L"registry-trace.bin",0x3152424e,&registry_sink);
    if(!st) st=initialize_sink(root,L"registry-trace.bin",0x3152424e,&com_sink);
    if(!st && nb_capture) {
        trace_sink *sinks[]={&file_sink,&registry_sink,&com_sink};
        for(unsigned i=0;i<3;i++) if(sinks[i]->mode!=2 || sinks[i]->output==INVALID_HANDLE_VALUE || sinks[i]->health)
            return sinks[i]->health?(unsigned)sinks[i]->health:ERROR_INVALID_DATA;
    }
    return st;
}
nb_file_event *nb_registry_trace_begin(const char *api,LPCWSTR key,LPCWSTR value,unsigned view,const char *route,HANDLE handle) {
    DWORD saved=GetLastError(); nb_file_event *e=begin(api,&registry_sink);
    if(e) {
        literal(e,"\"key\":"); string(e,key,-1); literal(e,",\"value\":"); string(e,value,-1);
        format(e,",\"view\":%u,\"route\":\"%s\",\"handle\":\"%p\",",view,route,handle);
    }
    SetLastError(saved); return e;
}
int nb_registry_trace_enabled(void) {
    return registry_sink.mode && registry_sink.output!=INVALID_HANDLE_VALUE && !InterlockedCompareExchange(&registry_sink.health,0,0);
}
void nb_registry_trace_number(nb_file_event *e,const char *field,DWORD number) {
    if(e) format(e,"\"%s\":%lu,",field,number);
}
void nb_registry_trace_raw(nb_file_event *e,nb_unicode *name) {
    if(!e) return;
    int valid=name && name->Length%2==0 && name->Length<=name->MaximumLength && (!name->Length || name->Buffer);
    literal(e,"\"requested_native\":"); string(e,valid?name->Buffer:NULL,valid?name->Length/2:0); literal(e,",");
}

nb_file_event *nb_com_trace_begin(const char *api,REFGUID clsid,REFGUID iid,DWORD flags,int local) {
    DWORD saved=GetLastError(); nb_file_event *e=begin(api,&com_sink);
    if(e) {
        wchar_t cls[40],id[40];
        literal(e,"\"clsid\":"); string(e,clsid && StringFromGUID2(clsid,cls,40)?cls:NULL,-1);
        literal(e,",\"iid\":"); string(e,iid && StringFromGUID2(iid,id,40)?id:NULL,-1);
        format(e,",\"flags\":%lu,\"route\":\"%s\",",flags,local?"local":"host");
    }
    SetLastError(saved); return e;
}
void nb_com_trace_module(nb_file_event *event,LPCWSTR path) {
    if(event) { literal(event,"\"interface_module\":"); string(event,path,-1); literal(event,","); }
}
