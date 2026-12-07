#ifndef NTBOX_INJECT_H
#define NTBOX_INJECT_H
#include <windows.h>
unsigned nb_inject(PROCESS_INFORMATION *process,const wchar_t *dll);
unsigned nb_inject_capture_observer(PROCESS_INFORMATION *process,const wchar_t *dll,const wchar_t *root);
int nb_runtime_loaded(DWORD pid,const wchar_t *dll);
#endif
