#ifndef NTBOX_MODULE_RETRY_H
#define NTBOX_MODULE_RETRY_H
/* Toolhelp snapshots can race concurrent loader-list changes. Retry that
 * documented transient error, retaining all other errors and a finite bound. */
#include <windows.h>
static unsigned nb_retry_modules(unsigned (*attempt)(void)) {
    for(unsigned i=0;i<64;i++) {
        unsigned status=attempt();
        if(status!=ERROR_BAD_LENGTH || i==63)return status;
        Sleep(i<8?0:1);
    }
    return ERROR_BAD_LENGTH;
}
#endif
