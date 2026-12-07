#ifndef NTBOX_FILE_BRIDGE_H
#define NTBOX_FILE_BRIDGE_H
#include "hooks.h"
/* HeapFree(GetProcessHeap(),0,*mapped) releases a non-NULL result. */
unsigned nb_file_translate(LPCWSTR input,wchar_t **mapped);
nb_binding *nb_ansi_file_bindings(unsigned *count);
nb_binding *nb_native_file_bindings(unsigned *count);
#endif
