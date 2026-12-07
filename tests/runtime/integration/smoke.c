#include "registry.h"
#include "win_platform.h"
/* Runs as an actual x86 or x64 process, no Python bitness dependency. */
void smoke_entry(void) {
    nb_registry *db=nb_new(); nb_key *key=0, *fresh=0;
    unsigned v=123, got=0, size=sizeof(got), type=0, created=0;
    const nb_char *path=(const nb_char*)L"HKEY_CURRENT_USER\\Software\\NTBoxTest";
    if(!db) ExitProcess(1);
    if(nb_seed_key(db,path,32,&key)) ExitProcess(2);
    if(nb_seed_value(db,key,(const nb_char*)L"Flag",4,&v,sizeof(v))) ExitProcess(3);
    nb_seal(db); v=456;
    if(nb_set(db,key,(const nb_char*)L"FLAG",4,&v,sizeof(v))) ExitProcess(4);
    if(nb_query(db,key,(const nb_char*)L"flag",&type,&got,&size) || got!=456 || type!=4) ExitProcess(5);
    if(nb_delete_key(db,key)) ExitProcess(6);
    if(nb_create(db,path,32,&fresh,&created) || !created || fresh==key) ExitProcess(7);
    if(nb_query(db,key,(const nb_char*)L"flag",&type,&got,&size)!=NB_KEY_DELETED) ExitProcess(8);
    if(nb_query(db,fresh,(const nb_char*)L"flag",&type,&got,&size)!=NB_NOT_FOUND) ExitProcess(9);
    nb_free(db); ExitProcess(0);
}
