#ifndef NTBOX_HOOKS_H
#define NTBOX_HOOKS_H
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
extern int nb_capture; /* Immutable after runtime initialization. */
typedef struct { const char *name; const wchar_t *provider; void *hook; FARPROC original; } nb_binding;
nb_binding *nb_registry_bindings(unsigned *count);
FARPROC nb_registry_original(const char *name,FARPROC fallback);
unsigned nb_registry_early_initialize(void);
unsigned nb_credentials_initialize(void);
unsigned nb_state_access_initialize(void);
nb_binding *nb_credential_bindings(unsigned *count);
unsigned nb_registry_providers_initialize(void);
nb_binding *nb_registry_provider_bindings(unsigned *count);
FARPROC nb_registry_provider_original(const char *name,FARPROC fallback);
FARPROC nb_registry_trampoline(FARPROC entry);
unsigned nb_registry_context_enter(unsigned provider);
int nb_registry_context_internal(void);
void nb_registry_context_restore(unsigned previous);
nb_binding *nb_ansi_registry_bindings(unsigned *count);
nb_binding *nb_native_bindings(unsigned *count);
unsigned nb_native_initialize(void);
nb_binding *nb_process_bindings(unsigned *count);
unsigned nb_process_initialize(void);
nb_binding *nb_file_bindings(unsigned *count);
unsigned nb_files_initialize(void);
unsigned nb_modules_initialize(void);
unsigned nb_modules_patch(void);
unsigned nb_shell_initialize(void);
nb_binding *nb_shell_bindings(unsigned *count);
unsigned nb_com_initialize(void);
HRESULT nb_managed_prepare(const wchar_t *root,const wchar_t *runtime,const wchar_t *plan);
nb_binding *nb_com_bindings(unsigned *count);
#endif
