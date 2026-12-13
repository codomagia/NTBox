/* Process-local registry and Win32/NT file entry hooks cover calls outside
 * patched application IATs. Routing/COW remain in the existing adapters. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string.h>
#include "hooks.h"
#include "file_bridge.h"
#include "MinHook.h"

static struct { FARPROC entry,trampoline; } originals[128];
static unsigned original_count;
static volatile LONG originals_ready;

FARPROC nb_registry_trampoline(FARPROC fallback) {
    if(!InterlockedCompareExchange(&originals_ready,0,0)) return fallback;
    for(unsigned i=0;i<original_count;i++)
        if(fallback==originals[i].entry) return originals[i].trampoline;
    return fallback;
}
FARPROC nb_registry_original(const char *name,FARPROC fallback) {
    return nb_registry_trampoline(nb_registry_provider_original(name,fallback));
}

unsigned nb_registry_early_initialize(void) {
    /* Capture over an external virtualizer keeps its existing provider chain.
     * No claim of early Capture coverage follows from this portable adapter. */
    if(nb_capture) return 0;
    MH_STATUS status=MH_Initialize();
    if(status!=MH_OK) return ERROR_INVALID_FUNCTION;
    unsigned wc,ac; nb_binding *wide=nb_registry_bindings(&wc),*ansi=nb_ansi_registry_bindings(&ac);
    unsigned pc;nb_binding *providers=nb_registry_provider_bindings(&pc);
    unsigned fc,fa;nb_binding *files=nb_file_bindings(&fc),*ansi_files=nb_ansi_file_bindings(&fa);
    unsigned nf;nb_binding *native_files=nb_native_file_bindings(&nf);
    unsigned proc_count;nb_binding *process=nb_process_bindings(&proc_count);
    unsigned shell_count;nb_binding *shell=nb_shell_bindings(&shell_count);
    unsigned cc;nb_binding *credentials=nb_credential_bindings(&cc);
    if(wc+ac+pc+fc+fa+nf+proc_count+shell_count+cc>128) { MH_Uninitialize(); return ERROR_INVALID_DATA; }
    nb_binding *tables[]={wide,ansi,providers,files,ansi_files,native_files,process,shell,credentials};unsigned sizes[]={wc,ac,pc,fc,fa,nf,proc_count,shell_count,cc};
    for(unsigned group=0;group<9;group++) for(unsigned i=0;i<sizes[group];i++) {
        nb_binding *binding=&tables[group][i]; LPVOID trampoline=NULL;
        if(!binding->original || MH_CreateHook((LPVOID)binding->original,binding->hook,&trampoline)!=MH_OK) {
            MH_Uninitialize(); original_count=0; return ERROR_INVALID_FUNCTION;
        }
        originals[original_count].entry=binding->original;
        originals[original_count++].trampoline=(FARPROC)trampoline;
    }
    /* Every original is available before any detour can execute. One transaction
     * suspends/resumes other threads once, outside DllMain, before app entry. */
    InterlockedExchange(&originals_ready,1);
    status=MH_EnableHook(MH_ALL_HOOKS);
    if(status!=MH_OK) {
        /* Initialization aborts and launcher terminates the suspended process.
         * Keep trampolines valid if partial enable/rollback was unsuccessful. */
        return ERROR_INVALID_FUNCTION;
    }
    return 0;
}
