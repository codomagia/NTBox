#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sddl.h>
#include "state.h"
#include "../ipc/protocol.h"
/* Prototype fixed-size little-endian message: no pointers cross the pipe.
 * Each connection carries one request and response. One owner serializes requests.
 * Ops: 1 set, 2 query, 3 delete-value, 4 checkpoint, 5 stop. */
typedef nb_message message;
typedef struct { nb_key *key; DWORD pid; HANDLE process; uint32_t id; } remote;
static remote handles[1024];
static uint32_t next_id=1;
/* Experimental in-process bootstrap has no launcher to send NB_STOP. */
static HANDLE lifetime_owner;
static void reap(void) {
    for(unsigned i=0;i<1024;i++) if(handles[i].key && WaitForSingleObject(handles[i].process,0)==WAIT_OBJECT_0) {
        CloseHandle(handles[i].process); memset(&handles[i],0,sizeof(remote));
    }
}
static remote *lookup(uint32_t id,DWORD pid) {
    for(unsigned i=0;i<1024;i++) if(handles[i].key && handles[i].id==id && handles[i].pid==pid) return &handles[i];
    return NULL;
}
static unsigned publish(nb_key *key,DWORD pid,uint32_t *id) {
    if(!next_id) return ERROR_TOO_MANY_OPEN_FILES;
    for(unsigned i=0;i<1024;i++) if(!handles[i].key) {
        HANDLE process=OpenProcess(SYNCHRONIZE,FALSE,pid);
        if(!process) return GetLastError();
        handles[i]=(remote){key,pid,process,next_id++}; *id=handles[i].id; return 0;
    }
    return ERROR_TOO_MANY_OPEN_FILES;
}
static BOOL finish(HANDLE pipe,OVERLAPPED *ov,BOOL done,DWORD *got,DWORD timeout) {
    if(!done && GetLastError()!=ERROR_IO_PENDING) return FALSE;
    if(!done && WaitForSingleObject(ov->hEvent,timeout)!=WAIT_OBJECT_0) {
        CancelIoEx(pipe,ov); GetOverlappedResult(pipe,ov,got,TRUE); return FALSE;
    }
    return GetOverlappedResult(pipe,ov,got,FALSE);
}
static BOOL transfer(HANDLE pipe,void *data,DWORD size,BOOL write) {
    OVERLAPPED ov={0}; ov.hEvent=CreateEventW(NULL,TRUE,FALSE,NULL);
    if(!ov.hEvent) return FALSE;
    DWORD got=0;
    BOOL done=write?WriteFile(pipe,data,size,&got,&ov):ReadFile(pipe,data,size,&got,&ov);
    BOOL ok=finish(pipe,&ov,done,&got,1500) && got==size;
    CloseHandle(ov.hEvent); return ok;
}
static BOOL connect_client(HANDLE pipe) {
    OVERLAPPED ov={0}; ov.hEvent=CreateEventW(NULL,TRUE,FALSE,NULL);
    if(!ov.hEvent) return FALSE;
    DWORD got=0; BOOL done=ConnectNamedPipe(pipe,&ov);
    BOOL ok;
    if(!done && GetLastError()==ERROR_PIPE_CONNECTED) ok=TRUE;
    else if(!done && GetLastError()==ERROR_IO_PENDING && lifetime_owner) {
        HANDLE waits[2]={ov.hEvent,lifetime_owner};
        if(WaitForMultipleObjects(2,waits,FALSE,INFINITE)==WAIT_OBJECT_0)
            ok=GetOverlappedResult(pipe,&ov,&got,FALSE);
        else { CancelIoEx(pipe,&ov); GetOverlappedResult(pipe,&ov,&got,TRUE); ok=FALSE; }
    } else ok=finish(pipe,&ov,done,&got,INFINITE);
    CloseHandle(ov.hEvent); return ok;
}
static PSECURITY_DESCRIPTOR pipe_acl(void) {
    HANDLE token; DWORD size=0; PSECURITY_DESCRIPTOR sd=NULL; LPWSTR sid=NULL;
    if(!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY,&token)) return NULL;
    GetTokenInformation(token,TokenUser,NULL,0,&size);
    TOKEN_USER *user=malloc(size);
    if(user && GetTokenInformation(token,TokenUser,user,size,&size) && ConvertSidToStringSidW(user->User.Sid,&sid)) {
        wchar_t proxy[32768];
        DWORD proxy_chars=GetEnvironmentVariableW(L"NTBOX_PROXY_EXE",proxy,32768);
        /* Opt-in entry bootstrap also serves same-user low-integrity children.
         * Keep the user-only DACL and nonce authentication; lower only this
         * ephemeral pipe's mandatory label, never files or the process token. */
        const wchar_t *label=proxy_chars && proxy_chars<32768?L"S:(ML;;NW;;;S-1-16-0)":L"";
        wchar_t sddl[512]; swprintf(sddl,512,L"D:P(A;;GA;;;%ls)%ls",sid,label);
        ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl,SDDL_REVISION_1,&sd,NULL);
    }
    if(sid) LocalFree(sid);
    free(user); CloseHandle(token); return sd;
}

/* A failed checkpoint must not leave a successful-looking in-memory change. */
static unsigned credential_mutation(nb_registry *db, message *m, const wchar_t *path,
                                    const unsigned char profile[32], int *fatal) {
    static const wchar_t key_path[] = L"HKEY_CURRENT_USER\\Software\\NTBox\\PortableCredentials";
    if (m->handle || m->view != 64 || wcscmp(m->path, key_path) || !m->name[0]) return ERROR_INVALID_PARAMETER;
    nb_key *key = NULL;
    unsigned st = m->op == NB_CREDENTIAL_SET ?
        nb_create(db, (const nb_char *)m->path, m->view, &key, NULL) :
        nb_open(db, (const nb_char *)m->path, m->view, &key);
    if (st) return st;
    unsigned old_type = 0, old_size = sizeof(m->data);
    unsigned char old_data[sizeof(m->data)];
    unsigned previous = nb_query(db, key, (const nb_char *)m->name, &old_type, old_data, &old_size);
    if (previous != 0 && previous != NB_NOT_FOUND) return previous;
    if (m->op == NB_CREDENTIAL_DELETE && previous == NB_NOT_FOUND) return NB_NOT_FOUND;
    st = m->op == NB_CREDENTIAL_SET ?
        nb_set(db, key, (const nb_char *)m->name, m->type, m->data, m->size) :
        nb_delete_value(db, key, (const nb_char *)m->name);
    if (!st) {
        st = nb_save_file(db, path, profile);
        if (st) {
            unsigned rollback = previous == 0 ?
                nb_set(db, key, (const nb_char *)m->name, old_type, old_data, old_size) :
                nb_delete_value(db, key, (const nb_char *)m->name);
            if (rollback) *fatal = 1;
        }
    }
    SecureZeroMemory(old_data, sizeof(old_data));
    return st;
}
int wmain(int argc,wchar_t **argv) {
    if(argc!=4 && argc!=6) return 64;
    wchar_t owner_pid[16];
    DWORD owner_chars=GetEnvironmentVariableW(L"NTBOX_BROKER_OWNER_PID",owner_pid,16);
    if(owner_chars) {
        if(owner_chars>=16) return 65;
        wchar_t *end; unsigned long pid=wcstoul(owner_pid,&end,10);
        if(!pid || *end) return 65;
        lifetime_owner=OpenProcess(SYNCHRONIZE,FALSE,(DWORD)pid);
        if(!lifetime_owner) return 65;
    }
    wchar_t session_hex[65]; unsigned char session[32];
    if(GetEnvironmentVariableW(L"NTBOX_SESSION",session_hex,65)!=64) return 65;
    for(int i=0;i<32;i++) {
        wchar_t pair[3]={session_hex[i*2],session_hex[i*2+1],0},*end;
        if(!iswxdigit(pair[0]) || !iswxdigit(pair[1])) return 65;
        session[i]=(unsigned char)wcstoul(pair,&end,16);
    }
    unsigned char profile[32];
    if(wcslen(argv[3])!=64) return 65;
    for(int i=0;i<32;i++) {
        wchar_t pair[3]={argv[3][i*2],argv[3][i*2+1],0},*tail;
        unsigned long v=wcstoul(pair,&tail,16); if(*tail) return 65; profile[i]=(unsigned char)v;
    }
    /* Exclusive sidecar prevents another broker owning this state path. */
    wchar_t lockpath[32768];
    if(wcslen(argv[2])>32000) return 65;
    swprintf(lockpath,32768,L"%ls.lock",argv[2]);
    HANDLE owner=CreateFileW(lockpath,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    if(owner==INVALID_HANDLE_VALUE) return 66;
    nb_registry *db=NULL;
    unsigned st=nb_load_file(argv[2],profile,&db);
    if(st==ERROR_FILE_NOT_FOUND) {
        if(argc==6) {
            st=nb_load_file(argv[4],profile,&db);
            if(st) { CloseHandle(owner); return 67; }
        } else { db=nb_new(); if(db) nb_seal(db); }
    }
    else if(st) { CloseHandle(owner); return 67; }
    if(!db) { CloseHandle(owner); return 68; }
    if(argc==6 && nb_set_root(db,(const nb_char*)argv[5])) { nb_free(db); CloseHandle(owner); return 67; }
    PSECURITY_DESCRIPTOR sd=pipe_acl();
    if(!sd) { nb_free(db); CloseHandle(owner); return 69; }
    SECURITY_ATTRIBUTES sa={sizeof(sa),sd,FALSE};
    HANDLE pipe=CreateNamedPipeW(argv[1],PIPE_ACCESS_DUPLEX|FILE_FLAG_FIRST_PIPE_INSTANCE|FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_MESSAGE|PIPE_READMODE_MESSAGE|PIPE_WAIT|PIPE_REJECT_REMOTE_CLIENTS,1,sizeof(message),sizeof(message),5000,&sa);
    LocalFree(sd);
    if(pipe==INVALID_HANDLE_VALUE) { nb_free(db); CloseHandle(owner); return 69; }
    int stop=0;
    while(!stop) {
        if(!connect_client(pipe)) break;
        message m; DWORD pid=0; reap();
        if(transfer(pipe,&m,sizeof(m),FALSE)) {
            st=NB_INVALID;
            if(memcmp(m.session,session,32)) st=ERROR_ACCESS_DENIED;
            else if(m.magic==NB_WIRE_MAGIC && m.size<=4096 && m.path[511]==0 && m.name[127]==0 && GetNamedPipeClientProcessId(pipe,&pid)) {
                nb_key *key=NULL;
                remote *r=m.handle?lookup(m.handle,pid):NULL;
                if(m.handle && !r) st=ERROR_INVALID_HANDLE;
                else {
                switch(m.op) {
                case NB_CREDENTIAL_SET: case NB_CREDENTIAL_DELETE: {
                    int fatal=0;
                    st=credential_mutation(db,&m,argv[2],profile,&fatal);
                    if(fatal)stop=2;
                    break; }
                case 1:
                    if(r) { key=r->key; st=0; } else st=nb_create(db,(nb_char*)m.path,m.view,&key,NULL);
                    if(!st) st=nb_set(db,key,(nb_char*)m.name,m.type,m.data,m.size);
                    break;
                case 2:
                    if(r) { key=r->key; st=0; } else st=nb_open(db,(nb_char*)m.path,m.view,&key);
                    if(!st) { m.size=4096; st=nb_query(db,key,(nb_char*)m.name,&m.type,m.data,&m.size); }
                    break;
                case 3:
                    if(r) { key=r->key; st=0; } else st=nb_open(db,(nb_char*)m.path,m.view,&key);
                    if(!st) st=nb_delete_value(db,key,(nb_char*)m.name);
                    break;
                case 4: case 5:
                    st=nb_save_file(db,argv[2],profile); if(!st && m.op==5) stop=1;
                    break;
                case 6: case 7:
                    { unsigned created=0;
                    st=m.op==6?nb_open(db,(nb_char*)m.path,m.view,&key):nb_create(db,(nb_char*)m.path,m.view,&key,&created);
                    m.index=created;
                    if(!st) st=publish(key,pid,&m.handle);
                    break; }
                case 8:
                    st=ERROR_INVALID_HANDLE;
                    if(r) { CloseHandle(r->process); memset(r,0,sizeof(*r)); st=0; }
                    break;
                case 9: case 10:
                    st=ERROR_INVALID_HANDLE;
                    if(r) { unsigned chars=128;
                        st=m.op==9?nb_enum_key(db,r->key,m.index,(nb_char*)m.name,&chars):nb_enum_value(db,r->key,m.index,(nb_char*)m.name,&chars,&m.type);
                        m.size=chars;
                    }
                    break;
                  case 11:
                      st=r?nb_delete_key(db,r->key):ERROR_INVALID_HANDLE; break;
                  case NB_INFO: {
                      nb_key_info info;
                      _Static_assert(sizeof(info)==NB_INFO_BYTES,"Key info wire size");
                      st=r?nb_info(db,r->key,&info):ERROR_INVALID_HANDLE;
                      if(!st) { memcpy(m.data,&info,sizeof(info)); m.size=sizeof(info); }
                      break; }
                }
                }
            }
            m.magic=st;
            memset(m.session,0,sizeof(m.session));
              if((m.op!=2 && m.op!=NB_INFO) || st) { if(m.op!=9 && m.op!=10) m.size=0; memset(m.data,0,sizeof(m.data)); }
            else if(m.size<4096) memset(m.data+m.size,0,4096-m.size);
            if(transfer(pipe,&m,sizeof(m),TRUE)) { unsigned char ack; transfer(pipe,&ack,1,FALSE); }
            SecureZeroMemory(&m,sizeof(m));
        }
        DisconnectNamedPipe(pipe);
    }
    if(!stop && lifetime_owner && WaitForSingleObject(lifetime_owner,0)==WAIT_OBJECT_0)
        stop=nb_save_file(db,argv[2],profile)==0;
    if(lifetime_owner) CloseHandle(lifetime_owner);
    for(unsigned i=0;i<1024;i++) if(handles[i].key) CloseHandle(handles[i].process);
    CloseHandle(pipe); nb_free(db); CloseHandle(owner); return stop==1?0:70;
}
