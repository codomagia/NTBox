#ifndef NTBOX_PROTOCOL_H
#define NTBOX_PROTOCOL_H
#include <stdint.h>
#include <stddef.h>
#include <wchar.h>
#define NB_WIRE_MAGIC 0x3242504eu
enum { NB_SET=1, NB_QUERY, NB_DELETE_VALUE, NB_CHECKPOINT, NB_STOP,
       NB_OPEN, NB_CREATE, NB_CLOSE, NB_ENUM_KEY, NB_ENUM_VALUE, NB_DELETE_KEY, NB_INFO,
       NB_CREDENTIAL_SET, NB_CREDENTIAL_DELETE };
/* NB_INFO data: five LE uint32s, nb_key_info field order; no pointer-sized fields. */
#define NB_INFO_BYTES 20u
typedef struct {
    uint32_t magic,op,view,type,size;
    wchar_t path[512],name[128];
    unsigned char data[4096],session[32];
    uint32_t handle,index;
} nb_message;
_Static_assert(sizeof(wchar_t)==2,"Windows UTF-16 required");
_Static_assert(sizeof(nb_message)==5436,"Wire layout mismatch");
_Static_assert(offsetof(nb_message,handle)==5428,"Wire offset mismatch");
#endif
