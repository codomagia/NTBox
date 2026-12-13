#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <aclapi.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hooks.h"

#define PATH_CAP 32768
#define RECORD_CAP 1024
#define TARGET_CAP 32

static int relative_path(wchar_t *path) {
    wchar_t *part=path;
    for(wchar_t *p=path;;p++) {
        if(*p==L'/' || *p==L'\\' || !*p) {
            if(p==part || p[-1]==L'.' || p[-1]==L' ') return 0;
            if(!*p) return 1;
            *p=L'\\';
            part=p+1;
        } else if(*p<32 || wcschr(L":*?\"<>|",*p)) return 0;
    }
}

static HANDLE open_directory(const wchar_t *path,DWORD access) {
    return CreateFileW(path,access,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,OPEN_EXISTING,
                       FILE_FLAG_BACKUP_SEMANTICS|FILE_FLAG_OPEN_REPARSE_POINT,NULL);
}

static DWORD final_directory(HANDLE directory,wchar_t *path) {
    BY_HANDLE_FILE_INFORMATION info;
    if(!GetFileInformationByHandle(directory,&info)) return GetLastError();
    if(!(info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY) ||
       (info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT)) return ERROR_INVALID_NAME;
    DWORD length=GetFinalPathNameByHandleW(directory,path,PATH_CAP,FILE_NAME_NORMALIZED);
    if(!length) return GetLastError();
    return length<PATH_CAP?ERROR_SUCCESS:ERROR_FILENAME_EXCED_RANGE;
}

static DWORD grant_directory(HANDLE directory) {
    HANDLE token;
    if(!OpenProcessToken(GetCurrentProcess(),TOKEN_QUERY,&token)) return GetLastError();
    BYTE storage[sizeof(TOKEN_USER)+SECURITY_MAX_SID_SIZE];
    DWORD size;
    BOOL ok=GetTokenInformation(token,TokenUser,storage,sizeof(storage),&size);
    DWORD result=ok?ERROR_SUCCESS:GetLastError();
    CloseHandle(token);
    if(result) return result;
    TOKEN_USER *user=(TOKEN_USER *)(void *)storage;
    PACL old_acl=NULL,new_acl=NULL;
    PSECURITY_DESCRIPTOR descriptor=NULL;
    result=GetSecurityInfo(directory,SE_FILE_OBJECT,DACL_SECURITY_INFORMATION,NULL,NULL,&old_acl,NULL,&descriptor);
    if(!result && old_acl) {
        EXPLICIT_ACCESSW access={0};
        access.grfAccessPermissions=FILE_ALL_ACCESS;
        access.grfAccessMode=GRANT_ACCESS;
        access.grfInheritance=SUB_CONTAINERS_ONLY_INHERIT; /* Dunamis opens directories, not files, with all access. */
        BuildTrusteeWithSidW(&access.Trustee,user->User.Sid);
        result=SetEntriesInAclW(1,&access,old_acl,&new_acl);
        if(!result) result=SetSecurityInfo(directory,SE_FILE_OBJECT,DACL_SECURITY_INFORMATION,NULL,NULL,new_acl,NULL);
    }
    LocalFree(new_acl);
    LocalFree(descriptor);
    return result;
}

static DWORD repair_directory(const wchar_t *path,const wchar_t *expected,wchar_t *actual) {
    HANDLE directory=open_directory(path,GENERIC_ALL);
    if(directory!=INVALID_HANDLE_VALUE) {
        DWORD result=final_directory(directory,actual);
        CloseHandle(directory);
        return result?result:_wcsicmp(actual,expected)?ERROR_INVALID_NAME:ERROR_SUCCESS;
    }
    if(GetLastError()!=ERROR_ACCESS_DENIED) return GetLastError();
    directory=open_directory(path,READ_CONTROL|WRITE_DAC|FILE_READ_ATTRIBUTES);
    if(directory==INVALID_HANDLE_VALUE) return GetLastError();
    DWORD result=final_directory(directory,actual);
    if(!result && _wcsicmp(actual,expected)) result=ERROR_INVALID_NAME;
    if(!result) result=grant_directory(directory);
    CloseHandle(directory);
    if(result) return result;
    directory=open_directory(path,GENERIC_ALL);
    if(directory==INVALID_HANDLE_VALUE) return GetLastError();
    result=final_directory(directory,actual);
    CloseHandle(directory);
    return result?result:_wcsicmp(actual,expected)?ERROR_INVALID_NAME:ERROR_SUCCESS;
}

unsigned nb_state_access_initialize(void) {
    wchar_t root[PATH_CAP],path[PATH_CAP];
    DWORD n=GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT",root,PATH_CAP);
    if(!n || n>=PATH_CAP-RECORD_CAP-32) return ERROR_INVALID_PARAMETER;
    swprintf(path,PATH_CAP,L"%ls\\.ntbox\\state-access.bin",root);
    FILE *file=_wfopen(path,L"rb");
    if(!file) {
        DWORD attributes=GetFileAttributesW(path);
        DWORD error=GetLastError();
        return attributes==INVALID_FILE_ATTRIBUTES && error==ERROR_FILE_NOT_FOUND?ERROR_SUCCESS:ERROR_ACCESS_DENIED;
    }
    uint32_t header[2];
    BYTE hash[32],launch[40];
    wchar_t (*records)[RECORD_CAP]=calloc(TARGET_CAP,sizeof(*records));
    int ok=records && fread(header,sizeof(header),1,file)==1 &&
        header[0]==0x3141424e && header[1] && header[1]<=TARGET_CAP &&
        fread(hash,sizeof(hash),1,file)==1 &&
        fread(records,sizeof(*records),header[1],file)==header[1] && fgetc(file)==EOF;
    fclose(file);
    if(!ok) { free(records); return ERROR_INVALID_DATA; }
    swprintf(path,PATH_CAP,L"%ls\\.ntbox\\launch.bin",root);
    file=_wfopen(path,L"rb");
    if(!file) { free(records); return ERROR_FILE_NOT_FOUND; }
    wchar_t state[RECORD_CAP];
    ok=fread(launch,sizeof(launch),1,file)==1 && !memcmp(launch,"NBL1",4) &&
        !memcmp(hash,launch+8,sizeof(hash)) && !fseek(file,40+2*RECORD_CAP*sizeof(wchar_t),SEEK_SET) &&
        fread(state,sizeof(state),1,file)==1 && !state[RECORD_CAP-1] && relative_path(state);
    fclose(file);
    size_t state_len=ok?wcslen(state):0;
    for(unsigned i=0;ok && i<header[1];i++) {
        wchar_t *path_record=records[i];
        ok=!path_record[RECORD_CAP-1] && relative_path(path_record) &&
            !_wcsnicmp(path_record,state,state_len) && path_record[state_len]==L'\\';
    }
    if(!ok) { free(records); return ERROR_INVALID_DATA; }
    HANDLE base=open_directory(root,FILE_READ_ATTRIBUTES);
    if(base==INVALID_HANDLE_VALUE) { free(records); return GetLastError(); }
    wchar_t canonical[PATH_CAP],expected[PATH_CAP],actual[PATH_CAP];
    DWORD result=final_directory(base,canonical);
    if(!result && wcslen(canonical)>=PATH_CAP-RECORD_CAP-1) result=ERROR_FILENAME_EXCED_RANGE;
    for(unsigned i=0;!result && i<header[1];i++) {
        swprintf(path,PATH_CAP,L"%ls\\%ls",root,records[i]);
        swprintf(expected,PATH_CAP,L"%ls\\%ls",canonical,records[i]);
        result=repair_directory(path,expected,actual);
    }
    CloseHandle(base);
    free(records);
    return result;
}
