#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"line=%d error=%lu\n",__LINE__,GetLastError()); return __LINE__; } } while(0)
static UINT page(void) { return AreFileApisANSI()?GetACP():GetOEMCP(); }
static int encode(const wchar_t *wide,char *bytes,int capacity) {
    return WideCharToMultiByte(page(),0,wide,-1,bytes,capacity,NULL,NULL);
}
static wchar_t different_character(void) {
    /* Select a real ACP/OEM difference when the machine offers one. */
    for(wchar_t ch=0x80;ch<0x500;ch++) {
        char a[8],b[8]; wchar_t x=0,y=0;
        int n=WideCharToMultiByte(GetACP(),0,&ch,1,a,8,NULL,NULL);
        int m=WideCharToMultiByte(GetOEMCP(),0,&ch,1,b,8,NULL,NULL);
        if(n && m && MultiByteToWideChar(GetACP(),0,a,n,&x,1)==1 &&
            MultiByteToWideChar(GetOEMCP(),0,b,m,&y,1)==1 && x==ch && y==ch && (n!=m || memcmp(a,b,n))) return ch;
    }
    return 'x';
}
int wmain(int argc,wchar_t **argv) {
    CHECK(argc==2);
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll"); CHECK(runtime);
    DWORD (WINAPI *check)(HMODULE)=(void*)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(void*)GetProcAddress(runtime,"NtboxCheckModule@4");
    CHECK(check && !check(GetModuleHandleW(NULL)));
    wchar_t path[32768],name[80]; char base[32768],a[32768],b[32768],c[32768];
    wchar_t ch=different_character();
    for(int mode=0;mode<2;mode++) {
        if(mode) SetFileApisToOEM(); else SetFileApisToANSI();
        CHECK(encode(argv[1],base,sizeof(base)));
        if(!CreateDirectoryA(base,NULL)) CHECK(GetLastError()==ERROR_ALREADY_EXISTS);
        swprintf(path,32768,L"%ls\\ansi-temp",argv[1]); CHECK(encode(path,c,sizeof(c)));
        CHECK(CreateDirectoryA(c,NULL));
        swprintf(name,80,L"mode-%d-%lc.txt",mode,ch);
        swprintf(path,32768,L"%ls\\ansi-temp\\%ls",argv[1],name); CHECK(encode(path,a,sizeof(a)));
        HANDLE file=CreateFileA(a,GENERIC_READ|GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
        CHECK(file!=INVALID_HANDLE_VALUE); DWORD n;
        CHECK(WriteFile(file,"ANSI",4,&n,NULL) && n==4); CHECK(CloseHandle(file));
        WIN32_FILE_ATTRIBUTE_DATA attr;
        CHECK(GetFileAttributesExA(a,GetFileExInfoStandard,&attr) && attr.nFileSizeLow==4);
        CHECK(GetFileAttributesA(a)!=INVALID_FILE_ATTRIBUTES);
        CHECK(SetFileAttributesA(a,FILE_ATTRIBUTE_READONLY)); CHECK(!DeleteFileA(a));
        CHECK(GetLastError()==ERROR_ACCESS_DENIED); CHECK(SetFileAttributesA(a,FILE_ATTRIBUTE_NORMAL));
        swprintf(path,32768,L"%ls\\copy.txt",argv[1]); CHECK(encode(path,b,sizeof(b)));
        CHECK(CopyFileA(a,b,TRUE));
        swprintf(path,32768,L"%ls\\moved.txt",argv[1]); CHECK(encode(path,c,sizeof(c)));
        CHECK(MoveFileA(b,c)); CHECK(MoveFileExA(c,b,0));
        CHECK(!MoveFileExA(b,NULL,MOVEFILE_DELAY_UNTIL_REBOOT)); CHECK(GetLastError()==ERROR_NOT_SUPPORTED);
        CHECK(DeleteFileA(b));
        swprintf(path,32768,L"%ls\\ansi-temp\\*",argv[1]); CHECK(encode(path,b,sizeof(b)));
        WIN32_FIND_DATAA data; HANDLE search=FindFirstFileA(b,&data); CHECK(search!=INVALID_HANDLE_VALUE);
        int found=0;
        do { wchar_t decoded[260]; CHECK(MultiByteToWideChar(CP_ACP,0,data.cFileName,-1,decoded,260));
             if(!wcscmp(name,decoded)) found++; } while(FindNextFileA(search,&data));
        CHECK(GetLastError()==ERROR_NO_MORE_FILES); CHECK(FindClose(search));
        CHECK(found==1);
        search=FindFirstFileExA(a,FindExInfoBasic,&data,FindExSearchNameMatch,NULL,0);
        CHECK(search!=INVALID_HANDLE_VALUE); CHECK(FindClose(search));
        /* Direct Windows reference: a relative path under physical cwd bypasses
         * the source mapping and still works after Unicode bundle relocation. */
        wchar_t root[32768],cwd[32768]; CHECK(GetCurrentDirectoryW(32768,cwd));
        CHECK(GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,32768));
        swprintf(path,32768,L"%ls\\.ntbox\\state\\files\\ansi-temp",root); CHECK(SetCurrentDirectoryW(path));
        CHECK(encode(name,b,sizeof(b))); WIN32_FIND_DATAA reference;
        search=FindFirstFileExA(b,FindExInfoBasic,&reference,FindExSearchNameMatch,NULL,0);
        CHECK(search!=INVALID_HANDLE_VALUE); CHECK(FindClose(search)); CHECK(SetCurrentDirectoryW(cwd));
        CHECK(!strcmp(data.cFileName,reference.cFileName) && !strcmp(data.cAlternateFileName,reference.cAlternateFileName));
        CHECK(data.dwFileAttributes==reference.dwFileAttributes && data.nFileSizeLow==reference.nFileSizeLow);
        CHECK(DeleteFileA(a));
        swprintf(path,32768,L"%ls\\ansi-temp",argv[1]); CHECK(encode(path,c,sizeof(c))); CHECK(RemoveDirectoryA(c));
        swprintf(path,32768,L"%ls\\missing.txt",argv[1]); CHECK(encode(path,c,sizeof(c)));
        CHECK(GetFileAttributesA(c)==INVALID_FILE_ATTRIBUTES && GetLastError()==ERROR_FILE_NOT_FOUND);
    }
    SetFileApisToANSI();
    swprintf(path,32768,L"%ls\\ansi-persistent.bin",argv[1]); CHECK(encode(path,a,sizeof(a)));
    HANDLE (WINAPI *open_file)(LPCSTR,DWORD,DWORD,LPSECURITY_ATTRIBUTES,DWORD,DWORD,HANDLE)=
        (void*)GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"CreateFileA"); CHECK(open_file);
    HANDLE file=open_file(a,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
    CHECK(file!=INVALID_HANDLE_VALUE); DWORD run=0,n;
    CHECK(ReadFile(file,&run,4,&n,NULL) && (n==0 || n==4)); run++;
    CHECK(SetFilePointer(file,0,NULL,FILE_BEGIN)!=INVALID_SET_FILE_POINTER);
    CHECK(WriteFile(file,&run,4,&n,NULL) && n==4); CHECK(CloseHandle(file));
    FILE *f=_wfopen(L"ansi-files-result.txt",L"w"); CHECK(f);
    fprintf(f,"run=%lu character=%u acp=%u oem=%u\n",run,ch,GetACP(),GetOEMCP()); CHECK(!fclose(f)); return 0;
}
