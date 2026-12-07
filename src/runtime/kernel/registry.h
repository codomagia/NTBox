#ifndef NTBOX_REGISTRY_H
#define NTBOX_REGISTRY_H
#include <stddef.h>
#include <stdint.h>
#define NB_API __declspec(dllexport)
typedef uint16_t nb_char;
typedef struct nb_registry nb_registry;
typedef struct nb_key nb_key;
/* Status values match Win32 where applicable. Buffers use byte counts for data,
 * UTF-16 code-unit counts (including terminator) for names. Not a Win32 shim. */
enum { NB_OK=0, NB_NOT_FOUND=2, NB_NOMEM=8, NB_INVALID=87,
       NB_MORE_DATA=234, NB_NO_MORE=259, NB_KEY_DELETED=1018,
       NB_HAS_CHILDREN=1020, NB_SEALED=5 };
enum { NB_VIEW32=32, NB_VIEW64=64 };
NB_API nb_registry *nb_new(void);
NB_API void nb_free(nb_registry *db);
/* Seed before sealing only; later edits never mutate the base values. */
NB_API unsigned nb_seed_key(nb_registry*, const nb_char*, unsigned view, nb_key**);
NB_API unsigned nb_seed_value(nb_registry*, nb_key*, const nb_char*, unsigned type, const void*, unsigned size);
NB_API unsigned nb_seed_binding(nb_registry*, nb_key*, const nb_char*, unsigned type,
                                const nb_char *relative,const nb_char *before,const nb_char *after);
NB_API unsigned nb_set_root(nb_registry*,const nb_char*);
NB_API void nb_seal(nb_registry*);
NB_API unsigned nb_open(nb_registry*, const nb_char*, unsigned view, nb_key**);
NB_API unsigned nb_create(nb_registry*, const nb_char*, unsigned view, nb_key**, unsigned *created);
NB_API unsigned nb_set(nb_registry*, nb_key*, const nb_char*, unsigned type, const void*, unsigned size);
NB_API unsigned nb_query(nb_registry*, nb_key*, const nb_char*, unsigned *type, void*, unsigned *size);
NB_API unsigned nb_delete_value(nb_registry*, nb_key*, const nb_char*);
NB_API unsigned nb_delete_key(nb_registry*, nb_key*);
NB_API unsigned nb_enum_key(nb_registry*, nb_key*, unsigned index, nb_char*, unsigned *chars);
NB_API unsigned nb_enum_value(nb_registry*, nb_key*, unsigned index, nb_char*, unsigned *chars, unsigned *type);
typedef struct {
    uint32_t subkeys,max_subkey_chars,values,max_value_chars,max_value_bytes;
} nb_key_info;
/* One locked snapshot of visible immediate children and base/COW values. */
NB_API unsigned nb_info(nb_registry*,nb_key*,nb_key_info*);
/* Visitor runs under lock, must not call back into this database. name=NULL
 * denotes key, non-NULL denotes value (including empty default value name). */
typedef unsigned (*nb_visitor)(void*, const nb_char*, unsigned, const nb_char*, unsigned, const void*, unsigned);
NB_API unsigned nb_visit(nb_registry*, nb_visitor, void*);
typedef unsigned (*nb_visitor_ex)(void*,const nb_char*,unsigned,const nb_char*,unsigned,const void*,unsigned,
                                 const nb_char*,const nb_char*,const nb_char*);
NB_API unsigned nb_visit_ex(nb_registry*,nb_visitor_ex,void*);
#endif
