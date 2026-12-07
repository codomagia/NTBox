#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>

void nb_proxy_export_start(void);
static INIT_ONCE ver_once = INIT_ONCE_STATIC_INIT;
static HMODULE ver_mod = NULL;

static BOOL CALLBACK load_version(PINIT_ONCE context, PVOID parameter, PVOID *result) {
    (void)context; (void)parameter; (void)result;
    wchar_t path[32768];
    UINT n = GetSystemDirectoryW(path, 32768);
    if (!n || n >= 32740) return FALSE;
    wcscat(path, L"\\version.dll");
    ver_mod = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    return ver_mod != NULL;
}

static FARPROC get_ver_proc(const char *name) {
    if (!InitOnceExecuteOnce(&ver_once, load_version, NULL, NULL)) return NULL;
    return GetProcAddress(ver_mod, name);
}

static void trigger_once(void) {
#if !defined(NTBOX_PROXY_NAMED_EXPORT) && !defined(NTBOX_PROXY_ENTRY_EXPORT_WRAPPER)
    nb_proxy_export_start();
#endif
}

BOOL WINAPI ntbox_GetFileVersionInfoA(LPCSTR a, DWORD b, DWORD c, LPVOID d) {
    typedef BOOL (WINAPI *fn_t)(LPCSTR, DWORD, DWORD, LPVOID);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoA");
    trigger_once();
    return f ? f(a, b, c, d) : FALSE;
}
BOOL WINAPI ntbox_GetFileVersionInfoByHandle(DWORD a, HANDLE b, PVOID *c, PDWORD d) {
    typedef BOOL (WINAPI *fn_t)(DWORD, HANDLE, PVOID *, PDWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoByHandle");
    return f ? f(a, b, c, d) : FALSE;
}
BOOL WINAPI ntbox_GetFileVersionInfoExA(DWORD a, LPCSTR b, DWORD c, DWORD d, LPVOID e) {
    typedef BOOL (WINAPI *fn_t)(DWORD, LPCSTR, DWORD, DWORD, LPVOID);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoExA");
    trigger_once();
    return f ? f(a, b, c, d, e) : FALSE;
}
BOOL WINAPI ntbox_GetFileVersionInfoExW(DWORD a, LPCWSTR b, DWORD c, DWORD d, LPVOID e) {
    typedef BOOL (WINAPI *fn_t)(DWORD, LPCWSTR, DWORD, DWORD, LPVOID);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoExW");
    trigger_once();
    return f ? f(a, b, c, d, e) : FALSE;
}
DWORD WINAPI ntbox_GetFileVersionInfoSizeA(LPCSTR a, LPDWORD b) {
    typedef DWORD (WINAPI *fn_t)(LPCSTR, LPDWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoSizeA");
    trigger_once();
    return f ? f(a, b) : 0;
}
DWORD WINAPI ntbox_GetFileVersionInfoSizeExA(DWORD a, LPCSTR b, LPDWORD c) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCSTR, LPDWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoSizeExA");
    trigger_once();
    return f ? f(a, b, c) : 0;
}
DWORD WINAPI ntbox_GetFileVersionInfoSizeExW(DWORD a, LPCWSTR b, LPDWORD c) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCWSTR, LPDWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoSizeExW");
    trigger_once();
    return f ? f(a, b, c) : 0;
}
DWORD WINAPI ntbox_GetFileVersionInfoSizeW(LPCWSTR a, LPDWORD b) {
    typedef DWORD (WINAPI *fn_t)(LPCWSTR, LPDWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoSizeW");
    trigger_once();
    return f ? f(a, b) : 0;
}
BOOL WINAPI ntbox_GetFileVersionInfoW(LPCWSTR a, DWORD b, DWORD c, LPVOID d) {
    typedef BOOL (WINAPI *fn_t)(LPCWSTR, DWORD, DWORD, LPVOID);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("GetFileVersionInfoW");
    trigger_once();
    return f ? f(a, b, c, d) : FALSE;
}
DWORD WINAPI ntbox_VerFindFileA(DWORD a, LPCSTR b, LPCSTR c, LPCSTR d, LPSTR e, PUINT f2, LPSTR g, PUINT h) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCSTR, LPCSTR, LPCSTR, LPSTR, PUINT, LPSTR, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerFindFileA");
    return f ? f(a, b, c, d, e, f2, g, h) : 0;
}
DWORD WINAPI ntbox_VerFindFileW(DWORD a, LPCWSTR b, LPCWSTR c, LPCWSTR d, LPWSTR e, PUINT f2, LPWSTR g, PUINT h) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCWSTR, LPCWSTR, LPCWSTR, LPWSTR, PUINT, LPWSTR, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerFindFileW");
    return f ? f(a, b, c, d, e, f2, g, h) : 0;
}
DWORD WINAPI ntbox_VerInstallFileA(DWORD a, LPCSTR b, LPCSTR c, LPCSTR d, LPCSTR e, LPCSTR f2, LPSTR g, PUINT h) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCSTR, LPCSTR, LPCSTR, LPCSTR, LPCSTR, LPSTR, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerInstallFileA");
    return f ? f(a, b, c, d, e, f2, g, h) : 0;
}
DWORD WINAPI ntbox_VerInstallFileW(DWORD a, LPCWSTR b, LPCWSTR c, LPCWSTR d, LPCWSTR e, LPCWSTR f2, LPWSTR g, PUINT h) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, LPWSTR, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerInstallFileW");
    return f ? f(a, b, c, d, e, f2, g, h) : 0;
}
DWORD WINAPI ntbox_VerLanguageNameA(DWORD a, LPSTR b, DWORD c) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPSTR, DWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerLanguageNameA");
    return f ? f(a, b, c) : 0;
}
DWORD WINAPI ntbox_VerLanguageNameW(DWORD a, LPWSTR b, DWORD c) {
    typedef DWORD (WINAPI *fn_t)(DWORD, LPWSTR, DWORD);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerLanguageNameW");
    return f ? f(a, b, c) : 0;
}
BOOL WINAPI ntbox_VerQueryValueA(LPCVOID a, LPCSTR b, LPVOID *c, PUINT d) {
    typedef BOOL (WINAPI *fn_t)(LPCVOID, LPCSTR, LPVOID *, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerQueryValueA");
    return f ? f(a, b, c, d) : FALSE;
}
BOOL WINAPI ntbox_VerQueryValueW(LPCVOID a, LPCWSTR b, LPVOID *c, PUINT d) {
    typedef BOOL (WINAPI *fn_t)(LPCVOID, LPCWSTR, LPVOID *, PUINT);
    fn_t f = (fn_t)(uintptr_t)get_ver_proc("VerQueryValueW");
    trigger_once();
    return f ? f(a, b, c, d) : FALSE;
}
