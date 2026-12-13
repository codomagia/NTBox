#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string.h>
#include "client.h"
static DWORD remaining(ULONGLONG deadline) {
    ULONGLONG now=GetTickCount64(); return now>=deadline?0:(DWORD)(deadline-now);
}
static unsigned io(HANDLE pipe,void *data,DWORD size,BOOL write,ULONGLONG deadline) {
    DWORD wait=remaining(deadline); if(!wait) return ERROR_TIMEOUT;
    OVERLAPPED ov={0}; ov.hEvent=CreateEventW(NULL,TRUE,FALSE,NULL);
    if(!ov.hEvent) return GetLastError();
    DWORD got=0; unsigned status=0;
    BOOL done=write?WriteFile(pipe,data,size,&got,&ov):ReadFile(pipe,data,size,&got,&ov);
    if(!done) {
        status=GetLastError();
        if(status==ERROR_IO_PENDING) {
            if(WaitForSingleObject(ov.hEvent,wait)!=WAIT_OBJECT_0) {
                CancelIoEx(pipe,&ov);
                GetOverlappedResult(pipe,&ov,&got,TRUE);
                status=ERROR_TIMEOUT;
            } else status=GetOverlappedResult(pipe,&ov,&got,FALSE)?0:GetLastError();
        }
    }
    if(!status && got!=size) status=ERROR_INVALID_DATA;
    CloseHandle(ov.hEvent); return status;
}
unsigned nb_session_from_environment(unsigned char session[32]) {
    wchar_t hex[65];
    if(GetEnvironmentVariableW(L"NTBOX_SESSION",hex,65)!=64) return ERROR_INVALID_PARAMETER;
    for(unsigned i=0;i<32;i++) {
        unsigned n=0;
        for(unsigned j=0;j<2;j++) {
            wchar_t c=hex[i*2+j]; unsigned digit;
            if(c>='0' && c<='9') digit=c-'0';
            else if(c>='a' && c<='f') digit=c-'a'+10;
            else if(c>='A' && c<='F') digit=c-'A'+10;
            else return ERROR_INVALID_PARAMETER;
            n=n*16+digit;
        }
        session[i]=(unsigned char)n;
    }
    return 0;
}
unsigned nb_request(const wchar_t *name,const unsigned char session[32],const nb_message *request,nb_message *response,unsigned timeout_ms) {
    if(!name || !session || !request || !response || !timeout_ms || timeout_ms>60000 ||
       wcsncmp(name,L"\\\\.\\pipe\\",9) || request->op<NB_SET || request->op>NB_CREDENTIAL_DELETE ||
       request->size>4096 || request->path[511] || request->name[127]) return ERROR_INVALID_PARAMETER;
    ULONGLONG deadline=GetTickCount64()+timeout_ms; HANDLE pipe;
    for(;;) {
        pipe=CreateFileW(name,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED|SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION,NULL);
        if(pipe!=INVALID_HANDLE_VALUE) break;
        DWORD err=GetLastError();
        if(err!=ERROR_FILE_NOT_FOUND && err!=ERROR_PIPE_BUSY) return err;
        DWORD wait=remaining(deadline); if(!wait) return ERROR_TIMEOUT;
        if(err==ERROR_PIPE_BUSY) WaitNamedPipeW(name,wait>20?20:wait);
        else Sleep(wait>10?10:wait);
    }
    DWORD mode=PIPE_READMODE_MESSAGE;
    if(!SetNamedPipeHandleState(pipe,&mode,NULL,NULL)) { unsigned st=GetLastError(); CloseHandle(pipe); return st; }
    nb_message sent=*request, received={0}; sent.magic=NB_WIRE_MAGIC;
    memcpy(sent.session,session,32);
    unsigned st=io(pipe,&sent,sizeof(sent),TRUE,deadline);
    SecureZeroMemory(&sent,sizeof(sent));
    if(!st) st=io(pipe,&received,sizeof(received),FALSE,deadline);
    if(!st && (received.op!=request->op || received.path[511] || received.name[127] ||
        (received.op==NB_QUERY && received.size>4096) ||
        (received.op==NB_INFO && !received.magic && received.size!=NB_INFO_BYTES))) st=ERROR_INVALID_DATA;
    if(!st) {
        unsigned char ack=1;
        /* Response already arrived. ACK failure cannot make a mutation safe to retry. */
        (void)io(pipe,&ack,1,TRUE,deadline);
        *response=received;
    }
    SecureZeroMemory(&received,sizeof(received));
    CloseHandle(pipe); return st;
}
