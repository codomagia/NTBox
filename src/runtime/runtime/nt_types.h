#ifndef NTBOX_NT_TYPES_H
#define NTBOX_NT_TYPES_H
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef LONG nb_status;
typedef struct { union { nb_status Status; PVOID Pointer; }; ULONG_PTR Information; } nb_io_status;
typedef struct { USHORT Length,MaximumLength; PWSTR Buffer; } nb_unicode;
typedef struct { ULONG Length; HANDLE RootDirectory; nb_unicode *ObjectName; ULONG Attributes;
                 PVOID SecurityDescriptor,SecurityQualityOfService; } nb_attributes;
#define NB_STATUS(x) ((nb_status)(x##u))
#define NB_SUCCESS ((nb_status)0)
#define NB_INVALID_INFO NB_STATUS(0xc0000003)
#define NB_LENGTH NB_STATUS(0xc0000004)
#define NB_INVALID_HANDLE NB_STATUS(0xc0000008)
#define NB_INVALID_PARAMETER NB_STATUS(0xc000000d)
#define NB_ACCESS NB_STATUS(0xc0000022)
#define NB_TOO_SMALL NB_STATUS(0xc0000023)
#define NB_MISSING NB_STATUS(0xc0000034)
#define NB_OVERFLOW NB_STATUS(0x80000005)
#define NB_NO_MORE NB_STATUS(0x8000001a)
#define NB_NOT_SUPPORTED NB_STATUS(0xc00000bb)
#define NB_MISALIGNED NB_STATUS(0x80000002)
#define NB_DELETED NB_STATUS(0xc000017c)
typedef nb_status (NTAPI *nb_nt_open_fn)(PHANDLE,ACCESS_MASK,nb_attributes*);
typedef nb_status (NTAPI *nb_nt_open_ex_fn)(PHANDLE,ACCESS_MASK,nb_attributes*,ULONG);
typedef nb_status (NTAPI *nb_nt_create_fn)(PHANDLE,ACCESS_MASK,nb_attributes*,ULONG,nb_unicode*,ULONG,PULONG);
typedef nb_status (NTAPI *nb_nt_set_fn)(HANDLE,nb_unicode*,ULONG,ULONG,PVOID,ULONG);
typedef nb_status (NTAPI *nb_nt_query_fn)(HANDLE,nb_unicode*,ULONG,PVOID,ULONG,PULONG);
typedef nb_status (NTAPI *nb_nt_enum_fn)(HANDLE,ULONG,ULONG,PVOID,ULONG,PULONG);
typedef nb_status (NTAPI *nb_nt_query_key_fn)(HANDLE,ULONG,PVOID,ULONG,PULONG);
typedef nb_status (NTAPI *nb_nt_delete_value_fn)(HANDLE,nb_unicode*);
typedef nb_status (NTAPI *nb_nt_handle_fn)(HANDLE);
typedef nb_status (NTAPI *nb_nt_create_file_fn)(PHANDLE,ACCESS_MASK,nb_attributes*,nb_io_status*,
    PLARGE_INTEGER,ULONG,ULONG,ULONG,ULONG,PVOID,ULONG);
typedef nb_status (NTAPI *nb_nt_open_file_fn)(PHANDLE,ACCESS_MASK,nb_attributes*,nb_io_status*,ULONG,ULONG);
typedef nb_status (NTAPI *nb_nt_file_attr_fn)(nb_attributes*,PVOID);
typedef nb_status (NTAPI *nb_nt_delete_file_fn)(nb_attributes*);
typedef nb_status (NTAPI *nb_nt_set_file_info_fn)(HANDLE,nb_io_status*,PVOID,ULONG,ULONG);
enum { NB_FILE_RENAME_INFORMATION=10, NB_FILE_RENAME_INFORMATION_EX=65 };
typedef struct {
    union { BOOLEAN ReplaceIfExists; ULONG Flags; };
    HANDLE RootDirectory;
    ULONG FileNameLength;
    WCHAR FileName[1];
} nb_file_rename;
#endif
