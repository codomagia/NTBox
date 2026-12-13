#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "state.h"
#define LIMIT (128u*1024u*1024u)
typedef struct { unsigned char *data; size_t size, capacity; } buffer;
static void wipe_free(void *data, size_t size) {
    if (data) SecureZeroMemory(data, size);
    free(data);
}
static unsigned append(buffer *b,const void *p,size_t n) {
    if(n>LIMIT-b->size) return ERROR_FILE_TOO_LARGE;
    if(b->size+n>b->capacity) {
        size_t cap=(b->size+n)*2; if(cap>LIMIT) cap=LIMIT;
        void *next=realloc(b->data,cap); if(!next) return NB_NOMEM;
        b->data=next; b->capacity=cap;
    }
    if(n) memcpy(b->data+b->size,p,n);
    b->size+=n; return 0;
}
static unsigned collect(void *ctx,const nb_char *path,unsigned view,const nb_char *name,unsigned type,const void *data,unsigned size,
    const nb_char *relative,const nb_char *before,const nb_char *after) {
    buffer *b=ctx;
    uint32_t lengths[3]={0};
    if(relative) {
        lengths[0]=(uint32_t)wcslen((const wchar_t*)relative)+1;
        lengths[1]=(uint32_t)wcslen((const wchar_t*)before)+1;
        lengths[2]=(uint32_t)wcslen((const wchar_t*)after)+1;
        size=12+(lengths[0]+lengths[1]+lengths[2])*2;
    }
    uint32_t h[5]={relative?2u:name?1u:0u,view,(uint32_t)wcslen((const wchar_t*)path)+1,
                  name?(uint32_t)wcslen((const wchar_t*)name)+1:0,type};
    unsigned st=append(b,h,sizeof(h));
    if(!st) st=append(b,&size,4);
    if(!st) st=append(b,path,h[2]*2);
    if(!st && name) st=append(b,name,h[3]*2);
    if(!st && name && !relative) st=append(b,data,size);
    if(!st && relative) {
        st=append(b,lengths,12);
        if(!st) st=append(b,relative,lengths[0]*2);
        if(!st) st=append(b,before,lengths[1]*2);
        if(!st) st=append(b,after,lengths[2]*2);
    }
    return st;
}
static uint32_t crc(const unsigned char *p,size_t n) {
    uint32_t c=~0u;
    while(n--) { c^=*p++; for(int i=0;i<8;i++) c=(c>>1)^(0xedb88320u & (0u-(c&1))); }
    return ~c;
}
unsigned nb_save_file(nb_registry *db,const wchar_t *path,const unsigned char profile[32]) {
    buffer b={0}; unsigned st=nb_visit_ex(db,collect,&b);
    if(st) { wipe_free(b.data,b.size); return st; }
    unsigned char header[48]={ 'N','B','S','1' };
    uint32_t size=(uint32_t)b.size, sum=crc(b.data,b.size);
    memcpy(header+4,profile,32); memcpy(header+36,&size,4); memcpy(header+40,&sum,4);
    wchar_t temp[32768];
    if(wcslen(path)>32000) { wipe_free(b.data,b.size); return NB_INVALID; }
    swprintf(temp,32768,L"%ls.%lu.%lu.tmp",path,GetCurrentProcessId(),GetTickCount());
    HANDLE f=CreateFileW(temp,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if(f==INVALID_HANDLE_VALUE) { unsigned error=GetLastError(); wipe_free(b.data,b.size); return error; }
    DWORD written=0;
    if(!WriteFile(f,header,48,&written,NULL) || written!=48) st=ERROR_WRITE_FAULT;
    if(!st && (!WriteFile(f,b.data,size,&written,NULL) || written!=size)) st=ERROR_WRITE_FAULT;
    if(!st && !FlushFileBuffers(f)) st=GetLastError();
    CloseHandle(f); wipe_free(b.data,b.size);
    if(!st && !MoveFileExW(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)) st=GetLastError();
    if(st) DeleteFileW(temp);
    return st;
}
static int string_ok(const unsigned char *p,uint32_t chars) {
    if(!chars || chars>32768) return 0;
    const nb_char *s=(const nb_char*)p;
    if(s[chars-1]) return 0;
    for(uint32_t i=0;i+1<chars;i++) if(!s[i]) return 0;
    return 1;
}
unsigned nb_load_file(const wchar_t *path,const unsigned char profile[32],nb_registry **out) {
    *out=NULL;
    HANDLE f=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    if(f==INVALID_HANDLE_VALUE) return GetLastError();
    LARGE_INTEGER len; DWORD got;
    if(!GetFileSizeEx(f,&len) || len.QuadPart<48 || len.QuadPart>LIMIT+48) { CloseHandle(f); return ERROR_INVALID_DATA; }
    unsigned char *bytes=malloc((size_t)len.QuadPart);
    if(!bytes) { CloseHandle(f); return NB_NOMEM; }
    int ok=ReadFile(f,bytes,(DWORD)len.QuadPart,&got,NULL) && got==(DWORD)len.QuadPart;
    CloseHandle(f);
    uint32_t size=0,sum=0;
    if(ok) { memcpy(&size,bytes+36,4); memcpy(&sum,bytes+40,4); }
    if(!ok || memcmp(bytes,"NBS1",4) || memcmp(bytes+4,profile,32) || size!=(uint32_t)len.QuadPart-48 || crc(bytes+48,size)!=sum) {
        wipe_free(bytes,(size_t)len.QuadPart); return ERROR_INVALID_DATA;
    }
    nb_registry *db=nb_new(); unsigned st=db?0:NB_NOMEM;
    size_t pos=48, end=(size_t)len.QuadPart;
    while(!st && pos<end) {
        uint32_t h[6];
        if(end-pos<sizeof(h)) { st=ERROR_INVALID_DATA; break; }
        memcpy(h,bytes+pos,sizeof(h)); pos+=sizeof(h);
        uint64_t need=(uint64_t)h[2]*2+(uint64_t)h[3]*2+h[5];
        if(h[0]>2 || need>end-pos || !string_ok(bytes+pos,h[2]) ||
           (h[0] && !string_ok(bytes+pos+h[2]*2,h[3])) || (!h[0] && (h[3]||h[4]||h[5]))) { st=ERROR_INVALID_DATA; break; }
        const nb_char *pathstr=(const nb_char*)(bytes+pos);
        nb_key *key=NULL;
        st=nb_seed_key(db,pathstr,h[1],&key); pos+=h[2]*2;
        if(!st && h[0]==1) st=nb_seed_value(db,key,(const nb_char*)(bytes+pos),h[4],bytes+pos+h[3]*2,h[5]);
        if(!st && h[0]==2) {
            const unsigned char *payload=bytes+pos+h[3]*2;
            uint32_t lengths[3]={0}; if(h[5]>=12) memcpy(lengths,payload,12);
            uint64_t expected=12+((uint64_t)lengths[0]+lengths[1]+lengths[2])*2;
            if(expected!=h[5] || !string_ok(payload+12,lengths[0]) ||
                !string_ok(payload+12+lengths[0]*2,lengths[1]) ||
                !string_ok(payload+12+(lengths[0]+lengths[1])*2,lengths[2])) st=ERROR_INVALID_DATA;
            else st=nb_seed_binding(db,key,(const nb_char*)(bytes+pos),h[4],(const nb_char*)(payload+12),
                (const nb_char*)(payload+12+lengths[0]*2),(const nb_char*)(payload+12+(lengths[0]+lengths[1])*2));
        }
        pos+=h[3]*2+h[5];
    }
    wipe_free(bytes,(size_t)len.QuadPart);
    if(st) { nb_free(db); return st; }
    nb_seal(db); *out=db; return 0;
}
