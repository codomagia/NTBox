#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "client.h"
int wmain(int argc,wchar_t **argv) {
    if(argc!=3) return 64;
    unsigned char session[32]; if(nb_session_from_environment(session)) return 65;
    nb_message req={0},res={0}; req.op=NB_CREATE; req.view=32;
    wcscpy(req.path,L"HKEY_CURRENT_USER\\NativeClient");
    unsigned st=nb_request(argv[1],session,&req,&res,300);
    if(!wcscmp(argv[2],L"timeout")) return st==ERROR_TIMEOUT?0:66;
    if(!wcscmp(argv[2],L"denied")) return !st && res.magic==ERROR_ACCESS_DENIED?0:67;
    if(st || res.magic) return 1;
    req.handle=res.handle;
    if(!wcscmp(argv[2],L"write")) {
        req.op=NB_SET; req.type=3; req.size=5; memcpy(req.data,"hello",5); wcscpy(req.name,L"shared");
        if(nb_request(argv[1],session,&req,&res,3000) || res.magic) return 2;
    }
    req.op=NB_QUERY; req.size=0; wcscpy(req.name,L"shared");
    if(nb_request(argv[1],session,&req,&res,3000) || res.magic || res.size!=5 || memcmp(res.data,"hello",5)) return 3;
    req.op=NB_CLOSE;
    if(nb_request(argv[1],session,&req,&res,3000) || res.magic) return 4;
    return 0;
}
