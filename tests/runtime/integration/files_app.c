#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#define CHECK(x) do { if(!(x)) { fwprintf(stderr,L"line=%d error=%lu\n",__LINE__,GetLastError()); return __LINE__; } } while(0)
static void join(wchar_t *out,const wchar_t *root,const wchar_t *tail) {
    swprintf(out,32768,L"%ls\\%ls",root,tail);
}
static DWORD WINAPI trace_worker(LPVOID path) {
    for(unsigned i=0;i<10;i++) if(GetFileAttributesW(path)!=INVALID_FILE_ATTRIBUTES || GetLastError()!=ERROR_FILE_NOT_FOUND) return 1;
    return 0;
}
int wmain(int argc,wchar_t **argv) {
    CHECK(argc==2 || argc==3);
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll"); CHECK(runtime);
    DWORD (WINAPI *check)(HMODULE)=(void*)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(void*)GetProcAddress(runtime,"NtboxCheckModule@4");
    CHECK(check && check(GetModuleHandleW(NULL))==0);
    wchar_t a[32768],b[32768],c[32768];
    if(argc==3) {
        join(a,argv[1],L"child.txt");
        HANDLE child_file=CreateFileW(a,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
        CHECK(child_file!=INVALID_HANDLE_VALUE); CHECK(CloseHandle(child_file)); return 0;
    }
    if(!CreateDirectoryW(argv[1],NULL)) CHECK(GetLastError()==ERROR_ALREADY_EXISTS);
    /* The helper itself creates a file. Its directory argument must be mapped
     * before Windows processes it, including relocated Unicode bundle roots. */
    CHECK(GetTempFileNameW(argv[1],L"nbx",0,a));
    CHECK(GetFileAttributesW(a)!=INVALID_FILE_ATTRIBUTES);CHECK(DeleteFileW(a));
    join(a,argv[1],L"scratch"); CHECK(CreateDirectoryW(a,NULL));
    join(a,argv[1],L"scratch\\данные.txt");
    HANDLE h=CreateFileW(a,GENERIC_READ|GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    CHECK(h!=INVALID_HANDLE_VALUE); DWORD n;
    CHECK(WriteFile(h,"portable",8,&n,NULL) && n==8); CHECK(CloseHandle(h));
    WIN32_FILE_ATTRIBUTE_DATA attrs;
    CHECK(GetFileAttributesExW(a,GetFileExInfoStandard,&attrs) && attrs.nFileSizeLow==8);
    CHECK(SetFileAttributesW(a,FILE_ATTRIBUTE_READONLY)); CHECK(!DeleteFileW(a));
    CHECK(GetLastError()==ERROR_ACCESS_DENIED); CHECK(SetFileAttributesW(a,FILE_ATTRIBUTE_NORMAL));
    join(b,argv[1],L"copy.txt"); CHECK(CopyFileW(a,b,TRUE)); CHECK(!CopyFileW(a,b,TRUE));
    join(c,argv[1],L"moved.txt"); CHECK(MoveFileW(b,c));
    CHECK(MoveFileExW(c,b,MOVEFILE_REPLACE_EXISTING));
    CHECK(!MoveFileExW(b,NULL,MOVEFILE_DELAY_UNTIL_REBOOT)); CHECK(GetLastError()==ERROR_NOT_SUPPORTED);
    CHECK(DeleteFileW(b));
    join(b,argv[1],L"scratch\\*"); WIN32_FIND_DATAW data;
    HANDLE search=FindFirstFileExW(b,FindExInfoStandard,&data,FindExSearchNameMatch,NULL,0);
    CHECK(search!=INVALID_HANDLE_VALUE); int found=0;
    do { if(!wcscmp(data.cFileName,L"данные.txt")) found++; } while(FindNextFileW(search,&data));
    CHECK(GetLastError()==ERROR_NO_MORE_FILES); CHECK(FindClose(search)); CHECK(found==1);
    /* Canonicalization, case and extended DOS prefix use the same mapping. */
    join(b,argv[1],L"scratch\\..\\scratch\\данные.txt");
    for(wchar_t *p=b;*p;p++) if(*p>='a' && *p<='z') *p-=32;
    CHECK(GetFileAttributesW(b)!=INVALID_FILE_ATTRIBUTES);
    CHECK(GetFileAttributesW(b+2)!=INVALID_FILE_ATTRIBUTES);
    swprintf(c,32768,L"\\\\?\\%ls",b); CHECK(GetFileAttributesW(c)!=INVALID_FILE_ATTRIBUTES);
    CHECK(DeleteFileW(a)); join(a,argv[1],L"scratch"); CHECK(RemoveDirectoryW(a));
    /* More specific rule overrides the parent; Python verifies its physical location. */
    join(a,argv[1],L"nested\\priority.txt");
    h=CreateFileW(a,GENERIC_WRITE,0,NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    CHECK(h!=INVALID_HANDLE_VALUE); CHECK(WriteFile(h,"specific",8,&n,NULL)); CHECK(CloseHandle(h));
    /* Dynamic export must return the same file hook. */
    HANDLE (WINAPI *open_file)(LPCWSTR,DWORD,DWORD,LPSECURITY_ATTRIBUTES,DWORD,DWORD,HANDLE)=
        (void*)GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"CreateFileW");
    join(a,argv[1],L"persistent.txt");
    h=open_file(a,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    CHECK(h!=INVALID_HANDLE_VALUE); DWORD old=0; CHECK(ReadFile(h,&old,4,&n,NULL));
    CHECK(n==0 || n==4); DWORD next=old+1; CHECK(SetFilePointer(h,0,NULL,FILE_BEGIN)!=INVALID_SET_FILE_POINTER);
    CHECK(WriteFile(h,&next,4,&n,NULL) && n==4); CHECK(CloseHandle(h));
    join(a,argv[1],L"missing.txt"); CHECK(GetFileAttributesW(a)==INVALID_FILE_ATTRIBUTES);
    CHECK(GetLastError()==ERROR_FILE_NOT_FOUND);
    swprintf(b,32768,L"%lsExtra\\boundary.txt",argv[1]);
    CHECK(GetFileAttributesW(b)!=INVALID_FILE_ATTRIBUTES);
    CHECK(GetModuleFileNameW(NULL,a,32768));
    swprintf(c,32768,L"\"%ls\" \"%ls\" child",a,argv[1]);
    STARTUPINFOW startup={0}; startup.cb=sizeof(startup); PROCESS_INFORMATION process={0};
    CHECK(CreateProcessW(a,c,NULL,NULL,FALSE,0,NULL,NULL,&startup,&process));
    CHECK(WaitForSingleObject(process.hProcess,10000)==WAIT_OBJECT_0);
    DWORD exit_code; CHECK(GetExitCodeProcess(process.hProcess,&exit_code) && !exit_code);
    CHECK(CloseHandle(process.hThread)); CHECK(CloseHandle(process.hProcess));
    join(a,argv[1],L"missing.txt"); HANDLE threads[4];
    for(unsigned i=0;i<4;i++) { threads[i]=CreateThread(NULL,0,trace_worker,a,0,NULL); CHECK(threads[i]); }
    CHECK(WaitForMultipleObjects(4,threads,TRUE,10000)==WAIT_OBJECT_0);
    for(unsigned i=0;i<4;i++) { CHECK(GetExitCodeThread(threads[i],&exit_code) && !exit_code); CHECK(CloseHandle(threads[i])); }
    join(a,argv[1],L"invalid-\n\t\".txt"); CHECK(GetFileAttributesW(a)==INVALID_FILE_ATTRIBUTES);
    DWORD (WINAPI *trace_status)(void)=(void*)GetProcAddress(runtime,"NtboxFileTraceStatus");
    DWORD (WINAPI *trace_dropped)(void)=(void*)GetProcAddress(runtime,"NtboxFileTraceDropped");
    if(!trace_status) trace_status=(void*)GetProcAddress(runtime,"NtboxFileTraceStatus@0");
    if(!trace_dropped) trace_dropped=(void*)GetProcAddress(runtime,"NtboxFileTraceDropped@0");
    CHECK(trace_status && trace_dropped);
    FILE *f=_wfopen(L"files-result.txt",L"w"); CHECK(f);
    fprintf(f,"run=%lu trace_status=%lu dropped=%lu\n",next,trace_status(),trace_dropped()); CHECK(!fclose(f));
    return 0;
}
