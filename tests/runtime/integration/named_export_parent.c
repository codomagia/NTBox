#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <dwrite.h>
static HRESULT (WINAPI *volatile import_anchor)(DWRITE_FACTORY_TYPE,REFIID,IUnknown **)=DWriteCreateFactory;
__declspec(dllexport) int WINAPI FixtureMain(uint64_t a,uint64_t b,uint64_t c,uint64_t d,uint64_t e,uint64_t f,double x,double y) {
 if(a!=11 || b!=22 || c!=33 || d!=44 || e!=55 || f!=66 || x!=1.25 || y!=2.5)return 71;
 if(!GetModuleHandleW(L"ntbox_runtime.dll"))return 72;
 HKEY key;DWORD value=0,size=4,type=0;
 if(RegOpenKeyExW(HKEY_CURRENT_USER,L"Software\\NTBoxExportTriggerFixture",0,KEY_QUERY_VALUE|KEY_SET_VALUE,&key))return 73;
 LONG status=RegQueryValueExW(key,L"Value",NULL,&type,(BYTE*)&value,&size);
 if(status || type!=REG_DWORD || value!=123){RegCloseKey(key);return 74;}
 value=456;status=RegSetValueExW(key,L"Seen",0,REG_DWORD,(BYTE*)&value,4);RegCloseKey(key);return status?75:0;
}
BOOL WINAPI DllMain(HINSTANCE module,DWORD reason,LPVOID reserved) {
 (void)reserved;if(reason==DLL_PROCESS_ATTACH){DisableThreadLibraryCalls(module);if(!import_anchor)return FALSE;}return TRUE;
}
