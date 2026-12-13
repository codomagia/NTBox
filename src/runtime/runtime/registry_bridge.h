#ifndef NTBOX_REGISTRY_BRIDGE_H
#define NTBOX_REGISTRY_BRIDGE_H
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
int nb_reg_resolve_host(HKEY handle,wchar_t path[512],unsigned *view);
#include "file_trace.h"
/* Shared adapter boundary: no separate NT handle table or registry database. */
int nb_reg_tagged(HANDLE);
int nb_reg_mapped(HKEY,LPCWSTR);
unsigned nb_reg_track(HKEY,LPCWSTR,HKEY,REGSAM);
void nb_reg_forget(HKEY);
int nb_reg_current_user_token(HANDLE);
LSTATUS nb_reg_open(HKEY,LPCWSTR,DWORD,REGSAM,PHKEY);
LSTATUS nb_reg_create(HKEY,LPCWSTR,REGSAM,PHKEY,LPDWORD);
LSTATUS nb_reg_set(HKEY,LPCWSTR,DWORD,const BYTE*,DWORD);
LSTATUS nb_reg_query(HKEY,LPCWSTR,LPDWORD,LPBYTE,LPDWORD);
LSTATUS nb_reg_close(HKEY);
LSTATUS nb_reg_delete_value(HKEY,LPCWSTR);
LSTATUS nb_reg_delete_key(HKEY,LPCWSTR);
LSTATUS nb_reg_delete_key_ex(HKEY,LPCWSTR,REGSAM,DWORD);
LSTATUS nb_reg_delete_handle(HKEY);
LSTATUS nb_reg_enum_key(HKEY,DWORD,LPWSTR,LPDWORD);
LSTATUS nb_reg_enum_value(HKEY,DWORD,LPWSTR,LPDWORD,LPDWORD,LPBYTE,LPDWORD);
LSTATUS nb_reg_path(HKEY,wchar_t path[512]);
nb_file_event *nb_reg_trace_begin(const char*,HKEY,LPCWSTR,LPCWSTR,REGSAM);
int nb_reg_trace_known(HKEY);
#endif
