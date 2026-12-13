/* Configured one-shot startup export for the named-export x64 adapter.
 * A mapped parent export is temporarily detoured while its dependency attaches.
 * Startup contract: one caller, outside loader callback. Restore before executing
 * original bytes; all heavy NTBox work runs in the common export bootstrap.
 * No filename/RVA knowledge in the virtualization kernel; see README.md.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#if !defined(__x86_64__)
#error This diagnostic trigger supports x64 only
#endif
static BYTE *trigger_entry;
static BYTE saved[14];
void nb_proxy_export_start(void);
static volatile LONG fired;
__attribute__((used,noinline)) static void trigger_start(void) {
 typedef BOOLEAN (NTAPI *callout_fn)(void);
 callout_fn callout=(callout_fn)(uintptr_t)GetProcAddress(GetModuleHandleW(L"ntdll.dll"),"RtlIsThreadWithinLoaderCallout");
 if(!callout || callout())ExitProcess(ERROR_DLL_INIT_FAILED);
 DWORD old,ignored;
 if(!VirtualProtect(trigger_entry,14,PAGE_EXECUTE_READWRITE,&old))ExitProcess(75);
 memcpy(trigger_entry,saved,14);FlushInstructionCache(GetCurrentProcess(),trigger_entry,14);
 if(!VirtualProtect(trigger_entry,14,old,&ignored))ExitProcess(75);
 InterlockedExchange(&fired,1);
 nb_proxy_export_start();
}
__attribute__((naked)) static void trigger_thunk(void) {
    __asm__ volatile(
        "pushfq\n\tpush %rax\n\tpush %rcx\n\tpush %rdx\n\tpush %rbx\n\t"
        "push %rbp\n\tpush %rsi\n\tpush %rdi\n\tpush %r8\n\tpush %r9\n\t"
        "push %r10\n\tpush %r11\n\tpush %r12\n\tpush %r13\n\tpush %r14\n\tpush %r15\n\t"
        "mov %rsp,%rax\n\tand $-16,%rsp\n\tsub $0x230,%rsp\n\t"
        "mov %rax,0x220(%rsp)\n\tfxsave64 0x20(%rsp)\n\tcall trigger_start\n\t"
        "fxrstor64 0x20(%rsp)\n\tmov 0x220(%rsp),%rsp\n\t"
        "pop %r15\n\tpop %r14\n\tpop %r13\n\tpop %r12\n\tpop %r11\n\tpop %r10\n\t"
        "pop %r9\n\tpop %r8\n\tpop %rdi\n\tpop %rsi\n\tpop %rbp\n\tpop %rbx\n\t"
        "pop %rdx\n\tpop %rcx\n\tpop %rax\n\tpopfq\n\tjmp *trigger_entry(%rip)");
}

#pragma pack(push,1)
typedef struct { char magic[4]; uint32_t version; BYTE hash[32]; wchar_t module[1024]; char symbol[128]; } export_plan;
typedef struct { char magic[4]; uint32_t version; BYTE hash[32]; wchar_t exe[1024]; } launch_prefix;
#pragma pack(pop)
_Static_assert(sizeof(export_plan)==2216,"export plan size");
static export_plan plan;
static wchar_t trigger_root[32768];
static BOOL path_for(const wchar_t *relative,wchar_t output[32768]) {
 if(!relative[0] || relative[0]=='\\' || relative[0]=='/' || wcschr(relative,':') || wcslen(relative)+wcslen(trigger_root)+2>=32768)return FALSE;
 const wchar_t *part=relative;
 for(const wchar_t *p=relative;;p++)if(!*p || *p=='/' || *p=='\\') {
  size_t n=(size_t)(p-part);if(!n || (n==2 && part[0]=='.' && part[1]=='.'))return FALSE;
  if(!*p)break;part=p+1;
 }
 wcscpy(output,trigger_root);wcscat(output,L"\\");wcscat(output,relative);
 for(wchar_t *p=output;*p;p++)if(*p==L'/')*p=L'\\';
 return TRUE;
}
/* Only simple Win32 file operations during loader callback. No runtime/COM,
 * heap allocation, thread synchronization, DLL loading or TOML parsing here. */
static BOOL read_prefix(const wchar_t *path,void *data,DWORD size,DWORD total) {
 HANDLE file=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT,NULL);
 if(file==INVALID_HANDLE_VALUE)return FALSE;
 BY_HANDLE_FILE_INFORMATION info;LARGE_INTEGER bytes;DWORD got=0;
 BOOL ok=GetFileInformationByHandle(file,&info) && !(info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT) &&
  GetFileSizeEx(file,&bytes) && bytes.QuadPart==total && ReadFile(file,data,size,&got,NULL) && got==size;
 CloseHandle(file);return ok;
}
BOOL nb_trigger_install(void) {
 wchar_t current[32768],path[32768],expected[32768];launch_prefix launch;
 DWORD count=GetModuleFileNameW(NULL,current,32768);if(!count || count>=32768)return FALSE;
 wcscpy(trigger_root,current);BOOL found=FALSE;
 for(unsigned i=0;i<16;i++) {
  wchar_t *slash=wcsrchr(trigger_root,L'\\');if(!slash)return FALSE;*slash=0;
  if(!path_for(L".ntbox/launch.bin",path))return FALSE;
  if(GetFileAttributesW(path)!=INVALID_FILE_ATTRIBUTES){found=TRUE;break;}
 }
 if(!found || !read_prefix(path,&launch,sizeof(launch),22698) || memcmp(launch.magic,"NBL1",4) ||
   (launch.version!=3 && launch.version!=4) || launch.exe[1023] || !path_for(launch.exe,expected))return FALSE;
 if(_wcsicmp(current,expected))return TRUE; /* Helpers have no root startup export. */
 if(!path_for(L".ntbox/bootstrap.bin",path) || !read_prefix(path,&plan,sizeof(plan),sizeof(plan)) ||
   memcmp(plan.magic,"NBE1",4) || plan.version!=1 || memcmp(plan.hash,launch.hash,32) ||
   plan.module[1023] || !plan.symbol[0] || plan.symbol[127] || !path_for(plan.module,path))return FALSE;
 for(unsigned i=0;plan.symbol[i];i++) {
  char c=plan.symbol[i];if(!((c>='A' && c<='Z') || (c>='a' && c<='z') || c=='_' || (i && c>='0' && c<='9')))return FALSE;
 }
 HMODULE parent=GetModuleHandleW(path);if(!parent)return FALSE;
 trigger_entry=(BYTE*)(uintptr_t)GetProcAddress(parent,plan.symbol);if(!trigger_entry)return FALSE;
 /* Forwarded exports or exports outside mapped image are not startup targets. */
 BYTE *image=(BYTE*)parent;IMAGE_DOS_HEADER *dos=(IMAGE_DOS_HEADER*)image;
 if(dos->e_magic!=IMAGE_DOS_SIGNATURE)return FALSE;
 IMAGE_NT_HEADERS64 *nt=(IMAGE_NT_HEADERS64*)(image+dos->e_lfanew);
 if(nt->Signature!=IMAGE_NT_SIGNATURE || nt->OptionalHeader.Magic!=IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
    nt->OptionalHeader.SizeOfImage<14 || trigger_entry<image ||
    (uintptr_t)(trigger_entry-image)>nt->OptionalHeader.SizeOfImage-14)return FALSE;
 DWORD old,ignored;if(!VirtualProtect(trigger_entry,14,PAGE_EXECUTE_READWRITE,&old))return FALSE;
 memcpy(saved,trigger_entry,14);trigger_entry[0]=0xff;trigger_entry[1]=0x25;memset(trigger_entry+2,0,4);
 uintptr_t destination=(uintptr_t)trigger_thunk;memcpy(trigger_entry+6,&destination,8);
 FlushInstructionCache(GetCurrentProcess(),trigger_entry,14);
 return VirtualProtect(trigger_entry,14,old,&ignored);
}
