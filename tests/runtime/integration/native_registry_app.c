#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "nt_types.h"
__declspec(dllimport) nb_status NTAPI NtCreateKey(PHANDLE,ACCESS_MASK,nb_attributes*,ULONG,nb_unicode*,ULONG,PULONG);
__declspec(dllimport) nb_status NTAPI NtOpenKey(PHANDLE,ACCESS_MASK,nb_attributes*);
__declspec(dllimport) nb_status NTAPI NtOpenKeyEx(PHANDLE,ACCESS_MASK,nb_attributes*,ULONG);
__declspec(dllimport) nb_status NTAPI NtSetValueKey(HANDLE,nb_unicode*,ULONG,ULONG,PVOID,ULONG);
__declspec(dllimport) nb_status NTAPI NtQueryValueKey(HANDLE,nb_unicode*,ULONG,PVOID,ULONG,PULONG);
__declspec(dllimport) nb_status NTAPI NtQueryKey(HANDLE,ULONG,PVOID,ULONG,PULONG);
__declspec(dllimport) nb_status NTAPI NtEnumerateKey(HANDLE,ULONG,ULONG,PVOID,ULONG,PULONG);
__declspec(dllimport) nb_status NTAPI NtEnumerateValueKey(HANDLE,ULONG,ULONG,PVOID,ULONG,PULONG);
__declspec(dllimport) nb_status NTAPI NtDeleteValueKey(HANDLE,nb_unicode*);
__declspec(dllimport) nb_status NTAPI NtDeleteKey(HANDLE);
__declspec(dllimport) nb_status NTAPI NtClose(HANDLE);
#define EXPECT(expr,wanted,code) do { nb_status s=(expr); if(s!=(wanted)) { fprintf(stderr,"native case %u: got %08lx expected %08lx\n",(unsigned)(code),(unsigned long)s,(unsigned long)(wanted)); return (code); } } while(0)
static nb_unicode str(wchar_t *text) { nb_unicode u={(USHORT)(wcslen(text)*2),(USHORT)(wcslen(text)*2),text}; return u; }
static ULONG u32(const BYTE *p) { ULONG v; memcpy(&v,p,4); return v; }
int wmain(int argc,wchar_t **argv) {
    wchar_t ready[64];
    if(argc!=2 || !GetEnvironmentVariableW(L"NTBOX_RUNTIME_ACTIVE",ready,64)) return 80;
    HMODULE runtime=GetModuleHandleW(L"ntbox_runtime.dll"),ntdll=GetModuleHandleW(L"ntdll.dll");
    typedef DWORD (WINAPI *check_fn)(HMODULE);
    check_fn check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule");
    if(!check) check=(check_fn)(uintptr_t)GetProcAddress(runtime,"NtboxCheckModule@4");
    if(!check || check(GetModuleHandleW(NULL))) return 81;
    nb_nt_set_fn set=(nb_nt_set_fn)(uintptr_t)GetProcAddress(ntdll,"NtSetValueKey");
    if((void*)set!=(void*)NtSetValueKey) return 82;
    HKEY parent; if(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software",0,KEY_READ,&parent)) return 83;
    wchar_t *leaf=wcsrchr(argv[1],L'\\'); if(!leaf) return 84;
    nb_unicode name=str(leaf+1);
    nb_attributes attrs={sizeof(attrs),(HANDLE)parent,&name,0x40,NULL,NULL};
    HANDLE h=NULL; ULONG disposition;
    EXPECT(NtCreateKey(&h,KEY_ALL_ACCESS,&attrs,0,NULL,0,&disposition),0,1);
    if(RegCloseKey(parent)) return 85;
    DWORD type,size=4,value=0;
    LSTATUS win=RegQueryValueExW((HKEY)h,L"counter",NULL,&type,(BYTE*)&value,&size);
    if(win && win!=ERROR_FILE_NOT_FOUND) return 86;
    DWORD old=value; value++;
    wchar_t counted_counter[7]; memcpy(counted_counter,L"counter",14);
    nb_unicode counter={14,14,counted_counter}; /* No NUL within this input buffer. */
    EXPECT(set(h,&counter,0,REG_DWORD,&value,4),0,2);
    size=4; DWORD got=0;
    if(RegQueryValueExW((HKEY)h,L"counter",NULL,&type,(BYTE*)&got,&size) || got!=value) return 87;
    union { uint64_t align; BYTE bytes[8192]; } out;
    ULONG required=0;
    EXPECT(NtQueryValueKey(h,&counter,2,NULL,0,&required),NB_TOO_SMALL,3);
    if(required!=16) return 88;
    memset(out.bytes,0xcc,sizeof(out.bytes));
    EXPECT(NtQueryValueKey(h,&counter,2,out.bytes,12,&required),NB_OVERFLOW,4);
    if(required!=16 || u32(out.bytes+4)!=REG_DWORD || u32(out.bytes+8)!=4 || out.bytes[12]!=0xcc) return 89;
    EXPECT(NtQueryValueKey(h,&counter,2,out.bytes,16,&required),0,5);
    if(u32(out.bytes+12)!=value) return 90;
    for(ULONG kind=0;kind<5;kind++) {
        EXPECT(NtQueryValueKey(h,&counter,kind,out.bytes,sizeof(out.bytes),&required),0,6);
        if(kind==0) { if(required!=26 || u32(out.bytes+8)!=14 || memcmp(out.bytes+12,L"counter",14)) return 91; }
        else if(kind==1 || kind==3) {
            ULONG offset=u32(out.bytes+8);
            if(offset%(kind==3?8:4) || u32(out.bytes+offset)!=value || u32(out.bytes+16)!=14) return 92;
        } else if(kind==4 && (required!=12 || u32(out.bytes)!=REG_DWORD || u32(out.bytes+8)!=value)) return 93;
    }
    EXPECT(NtQueryValueKey(h,&counter,4,out.bytes+1,32,&required),NB_MISALIGNED,7);
    EXPECT(NtQueryValueKey(h,&counter,99,out.bytes,32,&required),NB_INVALID_INFO,8);
    nb_unicode malformed=counter; malformed.Length=1;
    EXPECT(NtQueryValueKey(h,&malformed,2,out.bytes,32,&required),NB_INVALID_PARAMETER,9);
    EXPECT(NtQueryKey(h,3,out.bytes,sizeof(out.bytes),&required),0,10);
    ULONG native_bytes=u32(out.bytes);
    if(required!=4+native_bytes || memcmp(out.bytes+4,L"\\Registry\\User\\",30)) return 94;
    nb_unicode absolute={(USHORT)native_bytes,(USHORT)native_bytes,(PWSTR)(out.bytes+4)};
    attrs.RootDirectory=NULL; attrs.ObjectName=&absolute;
    HANDLE reopened;
    EXPECT(NtOpenKeyEx(&reopened,KEY_READ,&attrs,0),0,11);
    EXPECT(NtSetValueKey(reopened,&counter,0,REG_DWORD,&value,4),NB_ACCESS,12);
    if(RegCloseKey((HKEY)reopened)) return 95;
    wchar_t child_text[]=L"Child"; nb_unicode child=str(child_text);
    attrs.RootDirectory=h; attrs.ObjectName=&child;
    HANDLE ch;
    EXPECT(NtCreateKey(&ch,KEY_ALL_ACCESS,&attrs,0,NULL,0,&disposition),0,13);
    nb_unicode trailing_child=str(L"Child\\\\"); nb_attributes trailing_attrs=attrs; trailing_attrs.ObjectName=&trailing_child;
    HANDLE trailing_handle; EXPECT(NtOpenKeyEx(&trailing_handle,KEY_READ,&trailing_attrs,0),0,37);
    EXPECT(NtClose(trailing_handle),0,38);
    EXPECT(NtEnumerateKey(h,0,0,out.bytes,sizeof(out.bytes),&required),0,14);
    if(required!=26 || u32(out.bytes+12)!=10 || memcmp(out.bytes+16,L"Child",10)) return 96;
    EXPECT(NtEnumerateKey(h,0,1,out.bytes,sizeof(out.bytes),&required),0,15);
    if(required!=34 || u32(out.bytes+20)!=10) return 97;
    EXPECT(NtEnumerateKey(h,1,0,out.bytes,sizeof(out.bytes),&required),NB_NO_MORE,16);
    EXPECT(NtEnumerateValueKey(h,0,2,out.bytes,sizeof(out.bytes),&required),0,17);
    if(u32(out.bytes+12)!=value) return 98;
    EXPECT(NtDeleteKey(h),NB_STATUS(0xc0000121),18);
    EXPECT(NtDeleteKey(ch),0,19);
    EXPECT(NtQueryKey(ch,0,out.bytes,sizeof(out.bytes),&required),NB_DELETED,20);
    HANDLE fresh;
    EXPECT(NtCreateKey(&fresh,KEY_ALL_ACCESS,&attrs,0,NULL,0,&disposition),0,21);
    if(fresh==ch) return 99;
    EXPECT(NtClose(ch),0,22); EXPECT(NtClose(ch),NB_INVALID_HANDLE,23);
    EXPECT(NtDeleteKey(fresh),0,24);
    if(RegCloseKey((HKEY)fresh)) return 100;
    nb_unicode transient=str(L"transient");
    if(RegSetValueExW((HKEY)h,L"transient",0,REG_DWORD,(BYTE*)&value,4)) return 101;
    EXPECT(NtDeleteValueKey(h,&transient),0,25);
    size=0; if(RegQueryValueExW((HKEY)h,L"transient",NULL,&type,NULL,&size)!=ERROR_FILE_NOT_FOUND) return 102;
    EXPECT(NtClose(h),0,26);
    /* Real system key is opened/query/closed via original NT routines. */
    nb_unicode system_name=str(L"\\Registry\\Machine\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion");
    attrs.RootDirectory=NULL; attrs.ObjectName=&system_name;
    EXPECT(NtOpenKey(&h,KEY_READ,&attrs),0,27);
    EXPECT(NtQueryKey(h,0,out.bytes,sizeof(out.bytes),&required),0,28);
    /* Compare NT marshalling against Windows itself, using a read-only source. */
    HKEY virtual_key;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_ALL_ACCESS,&virtual_key)) return 105;
    nb_unicode product=str(L"ProductName");
    BYTE product_data[4096]; size=sizeof(product_data);
    if(RegQueryValueExW((HKEY)h,L"ProductName",NULL,&type,product_data,&size) ||
        RegSetValueExW(virtual_key,L"ProductName",0,type,product_data,size)) return 106;
    union { uint64_t align; BYTE bytes[8192]; } actual;
    for(ULONG kind=0;kind<5;kind++) {
        ULONG ref_size=0,own_size=0;
        nb_status ref=NtQueryValueKey(h,&product,kind,NULL,0,&ref_size);
        nb_status own=NtQueryValueKey((HANDLE)virtual_key,&product,kind,NULL,0,&own_size);
        if(ref!=own || ref_size!=own_size) { fprintf(stderr,"NT reference size kind=%lu: %08lx/%lu vs %08lx/%lu\n",kind,(ULONG)ref,ref_size,(ULONG)own,own_size); return 107; }
        ULONG lengths[5]={1,kind==4?8:kind==1 || kind==3?20:12,ref_size-1,ref_size,ref_size+8};
        for(unsigned j=0;j<5;j++) {
            ref=NtQueryValueKey(h,&product,kind,actual.bytes,lengths[j],&ref_size);
            own=NtQueryValueKey((HANDLE)virtual_key,&product,kind,out.bytes,lengths[j],&own_size);
            if(ref!=own || ref_size!=own_size) { fprintf(stderr,"NT reference buffer kind=%lu length=%lu: %08lx/%lu vs %08lx/%lu\n",kind,lengths[j],(ULONG)ref,ref_size,(ULONG)own,own_size); return 108; }
            if(!ref) {
                ULONG header=kind==4?8:kind==1 || kind==3?20:12;
                if(memcmp(actual.bytes,out.bytes,header)) { fprintf(stderr,"NT reference header kind=%lu\n",kind); return 109; }
                if(kind==0 && memcmp(actual.bytes+12,out.bytes+12,product.Length)) return 110;
                if(kind==1 || kind==3) {
                    ULONG offset=u32(actual.bytes+8);
                    if(memcmp(actual.bytes+20,out.bytes+20,product.Length) || memcmp(actual.bytes+offset,out.bytes+offset,size)) return 111;
                } else if((kind==2 || kind==4) && memcmp(actual.bytes+header,out.bytes+header,size)) return 112;
            }
        }
    }
    if(RegDeleteValueW(virtual_key,L"ProductName") || RegCloseKey(virtual_key)) return 113;
    if(RegOpenKeyExW(HKEY_CURRENT_USER,argv[1],0,KEY_ALL_ACCESS,&virtual_key)) return 114;
    if(RegSetValueExW(virtual_key,L"Параметр",0,REG_DWORD,(BYTE*)&value,4)) return 115;
    nb_unicode lowercase=str(L"параметр");
    EXPECT(NtQueryValueKey((HANDLE)virtual_key,&lowercase,0,out.bytes,sizeof(out.bytes),&required),0,31);
    if(u32(out.bytes+8)!=16 || memcmp(out.bytes+12,L"Параметр",16)) return 116;
    if(RegDeleteValueW(virtual_key,L"Параметр") || RegCloseKey(virtual_key)) return 117;
    EXPECT(NtClose(h),0,29);
    HANDLE file=CreateFileW(L"nt-close-test.tmp",GENERIC_WRITE,0,NULL,CREATE_ALWAYS,FILE_FLAG_DELETE_ON_CLOSE,NULL);
    if(file==INVALID_HANDLE_VALUE) return 103;
    EXPECT(NtClose(file),0,30);
    FILE *f=_wfopen(L"native-result.txt",L"w"); if(!f) return 104;
    fprintf(f,"old=%lu new=%lu\n",old,value); fclose(f); return 0;
}
