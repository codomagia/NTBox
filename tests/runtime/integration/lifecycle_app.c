#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "client.h"
int wmain(int argc,wchar_t **argv) {
    if(argc==2 && !wcscmp(argv[1],L"--child")) { Sleep(60000); return 0; }
    wchar_t pipe[128],cwd[32768],self[32768],cmd[32768]; unsigned char session[32];
    if(!GetEnvironmentVariableW(L"NTBOX_PIPE",pipe,128) || nb_session_from_environment(session)) return 1;
    nb_message req={0},res={0}; req.op=NB_SET; req.view=32; req.type=3; req.size=2;
    wcscpy(req.path,L"HKEY_CURRENT_USER\\Lifecycle"); wcscpy(req.name,L"written"); memcpy(req.data,"ok",2);
    if(nb_request(pipe,session,&req,&res,3000) || res.magic) return 2;
    GetCurrentDirectoryW(32768,cwd);
    FILE *f=_wfopen(L"observed.txt",L"w, ccs=UTF-8"); if(!f) return 3;
    fwprintf(f,L"cwd=%ls\n",cwd);
    for(int i=1;i<argc;i++) fwprintf(f,L"arg=%ls\n",argv[i]);
    GetModuleFileNameW(NULL,self,32768);
    if(wcslen(self)+16>=32768) { fclose(f); return 4; }
    swprintf(cmd,32768,L"\"%ls\" --child",self);
    STARTUPINFOW si={0}; si.cb=sizeof(si); PROCESS_INFORMATION pi={0};
    if(!CreateProcessW(self,cmd,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,NULL,&si,&pi)) { fclose(f); return 5; }
    fwprintf(f,L"child=%lu\n",pi.dwProcessId); fclose(f);
    CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
    for(int i=1;i<argc;i++) if(!wcscmp(argv[i],L"--linger")) Sleep(60000);
    return 23;
}
