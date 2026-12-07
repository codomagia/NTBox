#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#include "nt_types.h"
__declspec(dllimport) nb_status NTAPI NtCreateFile(PHANDLE,ACCESS_MASK,nb_attributes*,nb_io_status*,PLARGE_INTEGER,ULONG,ULONG,ULONG,ULONG,PVOID,ULONG);
__declspec(dllimport) nb_status NTAPI NtOpenFile(PHANDLE,ACCESS_MASK,nb_attributes*,nb_io_status*,ULONG,ULONG);
__declspec(dllimport) nb_status NTAPI NtQueryAttributesFile(nb_attributes*,PVOID);
__declspec(dllimport) nb_status NTAPI NtQueryFullAttributesFile(nb_attributes*,PVOID);
__declspec(dllimport) nb_status NTAPI NtDeleteFile(nb_attributes*);
__declspec(dllimport) nb_status NTAPI NtSetInformationFile(HANDLE,nb_io_status*,PVOID,ULONG,ULONG);
typedef struct { LARGE_INTEGER creation,access,write,change; ULONG attributes; } basic_info;
typedef struct { LARGE_INTEGER creation,access,write,change,allocation,size; ULONG attributes; } full_info;
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line=%d error=%lu\n",__LINE__,GetLastError()); return __LINE__; } } while(0)
static nb_attributes object(wchar_t *text,nb_unicode *name,HANDLE root) {
    name->Buffer=text; name->Length=(USHORT)(wcslen(text)*2); name->MaximumLength=name->Length;
    nb_attributes attr={sizeof(attr),root,name,0x40,NULL,NULL}; return attr;
}
static int rename_file(const wchar_t *source,const wchar_t *target,HANDLE root,ULONG info_class,DWORD value) {
    HANDLE file=CreateFileW(source,GENERIC_WRITE|DELETE,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,
        NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    CHECK(file!=INVALID_HANDLE_VALUE);
    DWORD written=0;
    CHECK(WriteFile(file,&value,sizeof(value),&written,NULL) && written==sizeof(value));

    size_t count=wcslen(target)*sizeof(wchar_t);
    size_t bytes=offsetof(nb_file_rename,FileName)+count;
    nb_file_rename *info=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,bytes);
    CHECK(info);
    info->Flags=1; /* ReplaceIfExists for either information class. */
    info->RootDirectory=root;
    info->FileNameLength=(ULONG)count;
    memcpy(info->FileName,target,count);
    nb_io_status io;
    SetLastError(0x12345678);
    CHECK(NtSetInformationFile(file,&io,info,(ULONG)bytes,info_class)==0);
    CHECK(io.Status==0 && GetLastError()==0x12345678);
    CHECK(info->RootDirectory==root && info->FileNameLength==count && !memcmp(info->FileName,target,count));
    HeapFree(GetProcessHeap(),0,info);
    CHECK(CloseHandle(file));
    return 0;
}
int wmain(int argc,wchar_t **argv) {
    CHECK(argc==2);
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll"); CHECK(runtime);
    DWORD (WINAPI *check)(HMODULE)=(void*)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(void*)GetProcAddress(runtime,"NtboxCheckModule@4");
    CHECK(check && !check(GetModuleHandleW(NULL)));
    if(!CreateDirectoryW(argv[1],NULL)) CHECK(GetLastError()==ERROR_ALREADY_EXISTS);
    wchar_t path[32768],win[32768]; nb_unicode name; nb_io_status io; HANDLE file=NULL;
    swprintf(path,32768,L"\\??\\%ls\\native.bin",argv[1]);
    nb_attributes attr=object(path,&name,NULL),saved_attr=attr; nb_unicode saved_name=name;
    memset(&io,0xcc,sizeof(io)); SetLastError(0x12345678);
    nb_status st=NtCreateFile(&file,GENERIC_READ|GENERIC_WRITE|SYNCHRONIZE,&attr,&io,NULL,FILE_ATTRIBUTE_NORMAL,
        FILE_SHARE_READ|FILE_SHARE_WRITE,3,0x20|0x40,NULL,0); /* OPEN_IF, SYNCHRONOUS_NONALERT, NON_DIRECTORY */
    CHECK(st==0 && io.Status==0 && (io.Information==1 || io.Information==2));
    CHECK(GetLastError()==0x12345678 && !memcmp(&attr,&saved_attr,sizeof(attr)) && !memcmp(&name,&saved_name,sizeof(name)));
    DWORD run=0,n; CHECK(ReadFile(file,&run,4,&n,NULL) && (n==0 || n==4)); run++;
    CHECK(SetFilePointer(file,0,NULL,FILE_BEGIN)!=INVALID_SET_FILE_POINTER);
    CHECK(WriteFile(file,&run,4,&n,NULL) && n==4); CHECK(CloseHandle(file));
    basic_info basic; full_info full;
    CHECK(NtQueryAttributesFile(&attr,&basic)==0 && !(basic.attributes&FILE_ATTRIBUTE_DIRECTORY));
    CHECK(NtQueryFullAttributesFile(&attr,&full)==0 && full.size.QuadPart==4);
    swprintf(win,32768,L"%ls\\native.bin",argv[1]);
    file=CreateFileW(win,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,OPEN_EXISTING,0,NULL); CHECK(file!=INVALID_HANDLE_VALUE);
    DWORD verify=0; CHECK(ReadFile(file,&verify,4,&n,NULL) && verify==run); CHECK(CloseHandle(file));
    /* Alternate DOS namespace and dynamic native export. */
    swprintf(path,32768,L"\\DosDevices\\%ls\\native.bin",argv[1]); attr=object(path,&name,NULL);
    /* Bypass NTBox's GetProcAddress and IAT adapters, as a system DLL can do. */
    typedef struct { USHORT length,capacity; char *buffer; } ansi_name;
    typedef nb_status (NTAPI *lookup_fn)(HMODULE,void*,USHORT,void**);
    HMODULE ntdll=GetModuleHandleW(L"ntdll.dll");
    lookup_fn lookup=(void*)GetProcAddress(ntdll,"LdrGetProcedureAddress");
    ansi_name entry={10,11,"NtOpenFile"};nb_nt_open_file_fn open_file=NULL;
    CHECK(lookup && lookup(ntdll,&entry,0,(void**)&open_file)==0 && open_file);
    CHECK(open_file(&file,GENERIC_READ|SYNCHRONIZE,&attr,&io,FILE_SHARE_READ|FILE_SHARE_WRITE,0x20|0x40)==0);
    CHECK(CloseHandle(file));
    /* Relative names use actual directory handles from either API. */
    HANDLE directory=CreateFileW(argv[1],FILE_LIST_DIRECTORY|SYNCHRONIZE,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,
        OPEN_EXISTING,FILE_FLAG_BACKUP_SEMANTICS,NULL); CHECK(directory!=INVALID_HANDLE_VALUE);
    wchar_t relative[]=L"native.bin"; attr=object(relative,&name,directory);
    CHECK(NtOpenFile(&file,GENERIC_READ|SYNCHRONIZE,&attr,&io,FILE_SHARE_READ|FILE_SHARE_WRITE,0x20|0x40)==0);
    CHECK(ReadFile(file,&verify,4,&n,NULL) && verify==run); CHECK(CloseHandle(file)); CHECK(CloseHandle(directory));
    /* Native-created directory handles also accept counted relative names. */
    swprintf(path,32768,L"\\??\\%ls\\nt-directory",argv[1]); attr=object(path,&name,NULL);
    CHECK(NtCreateFile(&directory,FILE_LIST_DIRECTORY|SYNCHRONIZE,&attr,&io,NULL,FILE_ATTRIBUTE_DIRECTORY,
        3,3,0x20|1,NULL,0)==0);
    wchar_t child[]=L"child.txt"; attr=object(child,&name,directory);
    CHECK(NtCreateFile(&file,GENERIC_READ|GENERIC_WRITE|SYNCHRONIZE,&attr,&io,NULL,FILE_ATTRIBUTE_NORMAL,
        3,3,0x20|0x40,NULL,0)==0);
    CHECK(WriteFile(file,"NT",2,&n,NULL) && n==2); CHECK(CloseHandle(file));
    CHECK(NtQueryFullAttributesFile(&attr,&full)==0 && full.size.QuadPart==2);
    CHECK(NtDeleteFile(&attr)==0); CHECK(CloseHandle(directory));
    swprintf(win,32768,L"%ls\\nt-directory",argv[1]); CHECK(RemoveDirectoryW(win));
    /* Relative path rooted above the owned source must still redirect. */
    wcscpy(win,argv[1]); wchar_t *tail=wcsrchr(win,'\\'); CHECK(tail); *tail++=0;
    directory=CreateFileW(win,FILE_LIST_DIRECTORY|SYNCHRONIZE,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,
        OPEN_EXISTING,FILE_FLAG_BACKUP_SEMANTICS,NULL); CHECK(directory!=INVALID_HANDLE_VALUE);
    swprintf(path,32768,L"%ls\\native.bin",tail); attr=object(path,&name,directory);
    CHECK(NtOpenFile(&file,GENERIC_READ|SYNCHRONIZE,&attr,&io,FILE_SHARE_READ|FILE_SHARE_WRITE,0x20|0x40)==0);
    CHECK(ReadFile(file,&verify,4,&n,NULL) && verify==run); CHECK(CloseHandle(file));
    wchar_t temporary[32768], backup[32768];
    swprintf(temporary,32768,L"%ls\\rename.tmp",argv[1]);
    swprintf(path,32768,L"%ls\\renamed.bin",tail);
    int rename_result=rename_file(temporary,path,directory,NB_FILE_RENAME_INFORMATION,123);
    CHECK(!rename_result);
    CHECK(CloseHandle(directory));
    swprintf(path,32768,L"\\??\\%ls\\renamed-ex.bin",argv[1]);
    rename_result=rename_file(temporary,path,NULL,NB_FILE_RENAME_INFORMATION_EX,456);
    CHECK(!rename_result);

    swprintf(win,32768,L"%ls\\renamed.bin",argv[1]);
    swprintf(path,32768,L"%ls\\renamed-ex.bin",argv[1]);
    swprintf(backup,32768,L"%ls\\replace-backup.bin",argv[1]);
    CHECK(ReplaceFileW(win,path,backup,0,NULL,NULL));
    swprintf(path,32768,L"\\??\\%ls\\delete-native.txt",argv[1]); attr=object(path,&name,NULL);
    CHECK(NtCreateFile(&file,GENERIC_WRITE|SYNCHRONIZE,&attr,&io,NULL,FILE_ATTRIBUTE_NORMAL,3,3,0x20|0x40,NULL,0)==0);
    CHECK(CloseHandle(file)); CHECK(NtDeleteFile(&attr)==0);
    swprintf(path,32768,L"\\??\\%ls\\missing.txt",argv[1]); attr=object(path,&name,NULL);
    CHECK(NtOpenFile(&file,GENERIC_READ|SYNCHRONIZE,&attr,&io,3,0x20|0x40)==NB_MISSING);
    CHECK(NtQueryAttributesFile(&attr,&basic)==NB_MISSING);
    CHECK(NtQueryFullAttributesFile(&attr,&full)==NB_MISSING); CHECK(NtDeleteFile(&attr)==NB_MISSING);
    name.Length=3; CHECK(NtOpenFile(&file,GENERIC_READ,&attr,&io,3,0x40)<0);
    FILE *f=_wfopen(L"native-files-result.txt",L"w"); CHECK(f); fprintf(f,"run=%lu\n",run); CHECK(!fclose(f)); return 0;
}
