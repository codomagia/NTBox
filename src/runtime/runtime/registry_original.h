#ifndef NTBOX_REGISTRY_ORIGINAL_H
#define NTBOX_REGISTRY_ORIGINAL_H
#include "hooks.h"
/* Function-like macros leave the function address in the fallback unexpanded.
 * Runtime calls use trampolines; application IATs keep the real export address. */
#define NB_REG_CALL(name,...) ((__typeof__(&name))(void*)nb_registry_original(#name,(FARPROC)(void*)name))(__VA_ARGS__)
#define RegOpenKeyExW(...) NB_REG_CALL(RegOpenKeyExW,__VA_ARGS__)
#define RegOpenUserClassesRoot(...) NB_REG_CALL(RegOpenUserClassesRoot,__VA_ARGS__)
#define RegGetValueW(...) NB_REG_CALL(RegGetValueW,__VA_ARGS__)
#define RegCreateKeyExW(...) NB_REG_CALL(RegCreateKeyExW,__VA_ARGS__)
#define RegSetValueExW(...) NB_REG_CALL(RegSetValueExW,__VA_ARGS__)
#define RegQueryValueExW(...) NB_REG_CALL(RegQueryValueExW,__VA_ARGS__)
#define RegCloseKey(...) NB_REG_CALL(RegCloseKey,__VA_ARGS__)
#define RegDeleteValueW(...) NB_REG_CALL(RegDeleteValueW,__VA_ARGS__)
#define RegDeleteKeyW(...) NB_REG_CALL(RegDeleteKeyW,__VA_ARGS__)
#define RegDeleteKeyExW(...) NB_REG_CALL(RegDeleteKeyExW,__VA_ARGS__)
#define RegEnumKeyExW(...) NB_REG_CALL(RegEnumKeyExW,__VA_ARGS__)
#define RegEnumValueW(...) NB_REG_CALL(RegEnumValueW,__VA_ARGS__)
#define RegQueryInfoKeyW(...) NB_REG_CALL(RegQueryInfoKeyW,__VA_ARGS__)
#define RegOpenKeyExA(...) NB_REG_CALL(RegOpenKeyExA,__VA_ARGS__)
#define RegCreateKeyExA(...) NB_REG_CALL(RegCreateKeyExA,__VA_ARGS__)
#define RegSetValueExA(...) NB_REG_CALL(RegSetValueExA,__VA_ARGS__)
#define RegQueryValueExA(...) NB_REG_CALL(RegQueryValueExA,__VA_ARGS__)
#define RegDeleteValueA(...) NB_REG_CALL(RegDeleteValueA,__VA_ARGS__)
#define RegDeleteKeyA(...) NB_REG_CALL(RegDeleteKeyA,__VA_ARGS__)
#define RegDeleteKeyExA(...) NB_REG_CALL(RegDeleteKeyExA,__VA_ARGS__)
#endif
