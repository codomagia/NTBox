#ifndef NTBOX_FILE_TRACE_H
#define NTBOX_FILE_TRACE_H
#include "hooks.h"
#include "nt_types.h"
typedef struct nb_file_event nb_file_event;
unsigned nb_file_trace_initialize(LPCWSTR root);
nb_file_event *nb_file_trace_begin(const char *api,LPCWSTR from,LPCWSTR mapped_from,LPCWSTR to,LPCWSTR mapped_to);
nb_file_event *nb_file_trace_begin_nt(const char *api,nb_attributes *attr,LPCWSTR mapped);
void nb_file_trace_end(nb_file_event *event,int success,DWORD code,DWORD last_error,int native,int routing_error);
nb_file_event *nb_registry_trace_begin(const char *api,LPCWSTR key,LPCWSTR value,unsigned view,
    const char *route,HANDLE handle);
void nb_registry_trace_number(nb_file_event *event,const char *field,DWORD number);
void nb_registry_trace_raw(nb_file_event *event,nb_unicode *name);
nb_file_event *nb_com_trace_begin(const char *api,REFGUID clsid,REFGUID iid,DWORD flags,int local);
void nb_com_trace_module(nb_file_event *event,LPCWSTR path);
int nb_registry_trace_enabled(void);
#endif
