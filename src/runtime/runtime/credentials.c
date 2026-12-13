#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wincred.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hooks.h"
#include "client.h"

/* Generic credentials are stored in the shared portable registry state. */
static wchar_t targets[32][128], pipe_name[128];
static unsigned target_count;
static unsigned char session[32];
typedef struct allocation { void *value; size_t size; struct allocation *next; } allocation;
static allocation *allocations;
static SRWLOCK allocation_lock = SRWLOCK_INIT;

static DWORD crc32(DWORD crc, const void *input, size_t size) {
    const BYTE *data = input;
    while (size--) {
        crc ^= *data++;
        for (unsigned bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ (0xedb88320u & (DWORD)-(LONG)(crc & 1));
    }
    return crc;
}

typedef struct {
    DWORD magic, flags, persist, blob, user, comment, alias;
    FILETIME written;
} credential_header;
#define CREDENTIAL_MAGIC 0x3143424eu
#define CREDENTIAL_KEY L"HKEY_CURRENT_USER\\Software\\NTBox\\PortableCredentials"

static BOOL WINAPI read_credential(LPCWSTR, DWORD, DWORD, PCREDENTIALW *);
static BOOL WINAPI write_credential(PCREDENTIALW, DWORD);
static BOOL WINAPI delete_credential(LPCWSTR, DWORD, DWORD);
static VOID WINAPI free_credential(PVOID);
static BOOL WINAPI read_credential_a(LPCSTR, DWORD, DWORD, PCREDENTIALA *);
static BOOL WINAPI write_credential_a(PCREDENTIALA, DWORD);
static BOOL WINAPI delete_credential_a(LPCSTR, DWORD, DWORD);
static BOOL WINAPI enumerate_credential_w(LPCWSTR, DWORD, DWORD *, PCREDENTIALW **);
static BOOL WINAPI enumerate_credential_a(LPCSTR, DWORD, DWORD *, PCREDENTIALA **);
static BOOL WINAPI rename_credential_w(LPCWSTR, LPCWSTR, DWORD, DWORD);
static BOOL WINAPI rename_credential_a(LPCSTR, LPCSTR, DWORD, DWORD);
static nb_binding bindings[] = {
    {"CredReadW", L"advapi32.dll", read_credential, NULL},
    {"CredWriteW", L"advapi32.dll", write_credential, NULL},
    {"CredDeleteW", L"advapi32.dll", delete_credential, NULL},
    {"CredFree", L"advapi32.dll", free_credential, NULL},
    {"CredReadA", L"advapi32.dll", read_credential_a, NULL},
    {"CredWriteA", L"advapi32.dll", write_credential_a, NULL},
    {"CredDeleteA", L"advapi32.dll", delete_credential_a, NULL},
    {"CredEnumerateW", L"advapi32.dll", enumerate_credential_w, NULL},
    {"CredEnumerateA", L"advapi32.dll", enumerate_credential_a, NULL},
    {"CredRenameW", L"advapi32.dll", rename_credential_w, NULL},
    {"CredRenameA", L"advapi32.dll", rename_credential_a, NULL}
};

nb_binding *nb_credential_bindings(unsigned *count) {
    *count = target_count ? (unsigned)(sizeof(bindings) / sizeof(bindings[0])) : 0;
    if (*count) {
        HMODULE module = GetModuleHandleW(L"advapi32.dll");
        if (module && GetProcAddress(module, "CredRenameW") == GetProcAddress(module, "CredRenameA"))
            --*count;
    }
    return bindings;
}

static int selected(LPCWSTR name, DWORD type) {
    if (!name || type != CRED_TYPE_GENERIC) return 0;
    for (unsigned i = 0; i < target_count; i++)
        if (!_wcsicmp(name, targets[i])) return 1;
    return 0;
}

static unsigned broker(nb_message *message) {
    nb_message response;
    unsigned previous = nb_registry_context_enter(2);
    if (previous == TLS_OUT_OF_INDEXES) return ERROR_NOT_ENOUGH_MEMORY;
    unsigned status = nb_request(pipe_name, session, message, &response, 5000);
    nb_registry_context_restore(previous);
    if (!status) { *message = response; status = response.magic; }
    return status;
}

static unsigned exchange(unsigned operation, LPCWSTR name, nb_message *message) {
    message->op = operation;
    message->view = 64;
    wcscpy(message->path, CREDENTIAL_KEY);
    if (name) wcscpy(message->name, name);
    return broker(message);
}

static BOOL fail(DWORD error) { SetLastError(error); return FALSE; }

/* Unsupported operations fail closed when they could expose a selected entry. */
static int selected_a(LPCSTR name, DWORD type) {
    if (!name || type != CRED_TYPE_GENERIC) return 0;
    wchar_t wide[128];
    int length = MultiByteToWideChar(CP_ACP, 0, name, -1, wide, 128);
    if (!length) return -1;
    return selected(wide, type);
}

static int includes_selected(LPCWSTR filter) {
    if (!filter) return 1;
    const wchar_t *star = wcschr(filter, L'*');
    size_t length = star ? (size_t)(star - filter) : wcslen(filter);
    for (unsigned i = 0; i < target_count; i++)
        if (!_wcsnicmp(filter, targets[i], length)) return 1;
    return 0;
}

static BOOL WINAPI read_credential_a(LPCSTR name, DWORD type, DWORD flags, PCREDENTIALA *out) {
    if (selected_a(name, type)) return fail(ERROR_NOT_SUPPORTED);
    typedef BOOL (WINAPI *function)(LPCSTR, DWORD, DWORD, PCREDENTIALA *);
    return ((function)nb_registry_trampoline(bindings[4].original))(name, type, flags, out);
}

static BOOL WINAPI write_credential_a(PCREDENTIALA item, DWORD flags) {
    if (item && selected_a(item->TargetName, item->Type)) return fail(ERROR_NOT_SUPPORTED);
    typedef BOOL (WINAPI *function)(PCREDENTIALA, DWORD);
    return ((function)nb_registry_trampoline(bindings[5].original))(item, flags);
}

static BOOL WINAPI delete_credential_a(LPCSTR name, DWORD type, DWORD flags) {
    if (selected_a(name, type)) return fail(ERROR_NOT_SUPPORTED);
    typedef BOOL (WINAPI *function)(LPCSTR, DWORD, DWORD);
    return ((function)nb_registry_trampoline(bindings[6].original))(name, type, flags);
}

static BOOL WINAPI enumerate_credential_a(LPCSTR filter, DWORD flags, DWORD *count, PCREDENTIALA **out) {
    wchar_t wide[512];
    if (!filter || !MultiByteToWideChar(CP_ACP, 0, filter, -1, wide, 512) || includes_selected(wide))
        return fail(ERROR_NOT_SUPPORTED);
    typedef BOOL (WINAPI *function)(LPCSTR, DWORD, DWORD *, PCREDENTIALA **);
    return ((function)nb_registry_trampoline(bindings[8].original))(filter, flags, count, out);
}

static BOOL WINAPI rename_credential_w(LPCWSTR old_name, LPCWSTR new_name, DWORD type, DWORD flags) {
    (void)old_name; (void)new_name; (void)type; (void)flags;
    return fail(ERROR_NOT_SUPPORTED);
}

static BOOL WINAPI rename_credential_a(LPCSTR old_name, LPCSTR new_name, DWORD type, DWORD flags) {
    (void)old_name; (void)new_name; (void)type; (void)flags;
    return fail(ERROR_NOT_SUPPORTED);
}

static size_t string_bytes(LPCWSTR value) {
    return value ? (wcslen(value) + 1) * sizeof(wchar_t) : 0;
}

static BOOL WINAPI write_credential(PCREDENTIALW item, DWORD flags) {
    if (!item || !selected(item->TargetName, item->Type)) {
        typedef BOOL (WINAPI *function)(PCREDENTIALW, DWORD);
        return ((function)nb_registry_trampoline(bindings[1].original))(item, flags);
    }
    if (flags || item->AttributeCount || item->Persist != CRED_PERSIST_LOCAL_MACHINE ||
        (item->CredentialBlobSize && !item->CredentialBlob))
        return fail(ERROR_NOT_SUPPORTED);
    size_t user = string_bytes(item->UserName), comment = string_bytes(item->Comment);
    size_t alias = string_bytes(item->TargetAlias);
    if (user > 4096 || comment > 4096 || alias > 4096 || item->CredentialBlobSize > 4096)
        return fail(ERROR_INVALID_PARAMETER);
    size_t total = sizeof(credential_header) + user + comment + alias + item->CredentialBlobSize;
    if (total > sizeof(((nb_message *)0)->data)) return fail(ERROR_INVALID_PARAMETER);
    nb_message message = {0};
    credential_header header = {CREDENTIAL_MAGIC, item->Flags, item->Persist,
        item->CredentialBlobSize, (DWORD)user, (DWORD)comment, (DWORD)alias, {0, 0}};
    GetSystemTimeAsFileTime(&header.written);
    BYTE *cursor = message.data;
    memcpy(cursor, &header, sizeof(header)); cursor += sizeof(header);
    if (user) { memcpy(cursor, item->UserName, user); cursor += user; }
    if (comment) { memcpy(cursor, item->Comment, comment); cursor += comment; }
    if (alias) { memcpy(cursor, item->TargetAlias, alias); cursor += alias; }
    if (header.blob) memcpy(cursor, item->CredentialBlob, header.blob);
    message.size = (DWORD)total;
    message.type = REG_BINARY;
    unsigned status = exchange(NB_CREDENTIAL_SET, item->TargetName, &message);
    SecureZeroMemory(&message, sizeof(message));
    return status ? fail(status) : TRUE;
}

static BOOL valid_string(const BYTE *data, DWORD size) {
    return !size || (!(size % sizeof(wchar_t)) && size >= sizeof(wchar_t) &&
        ((const wchar_t *)data)[size / sizeof(wchar_t) - 1] == L'\0');
}

static BOOL WINAPI read_credential(LPCWSTR name, DWORD type, DWORD flags, PCREDENTIALW *out) {
    if (!selected(name, type)) {
        typedef BOOL (WINAPI *function)(LPCWSTR, DWORD, DWORD, PCREDENTIALW *);
        return ((function)nb_registry_trampoline(bindings[0].original))(name, type, flags, out);
    }
    if (flags || !out) return fail(ERROR_INVALID_PARAMETER);
    *out = NULL;
    nb_message message = {0};
    unsigned status = exchange(NB_QUERY, name, &message);
    if (status) return fail(status == ERROR_FILE_NOT_FOUND ? ERROR_NOT_FOUND : status);
    if (message.type != REG_BINARY || message.size < sizeof(credential_header)) {
        SecureZeroMemory(&message, sizeof(message)); return fail(ERROR_INVALID_DATA);
    }
    credential_header header;
    memcpy(&header, message.data, sizeof(header));
    if (header.user > sizeof(message.data) || header.comment > sizeof(message.data) ||
        header.alias > sizeof(message.data) || header.blob > sizeof(message.data)) {
        SecureZeroMemory(&message, sizeof(message)); return fail(ERROR_INVALID_DATA);
    }
    size_t length = sizeof(header) + (size_t)header.user + header.comment + header.alias + header.blob;
    if (header.magic != CREDENTIAL_MAGIC || length != message.size) {
        SecureZeroMemory(&message, sizeof(message)); return fail(ERROR_INVALID_DATA);
    }
    const BYTE *data = message.data + sizeof(header);
    if (!valid_string(data, header.user) ||
        !valid_string(data + header.user, header.comment) ||
        !valid_string(data + header.user + header.comment, header.alias)) {
        SecureZeroMemory(&message, sizeof(message)); return fail(ERROR_INVALID_DATA);
    }
    size_t target_bytes = string_bytes(name);
    size_t payload = target_bytes + header.user + header.comment + header.alias + header.blob;
    CREDENTIALW *item = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*item) + payload);
    allocation *node = HeapAlloc(GetProcessHeap(), 0, sizeof(*node));
    if (!item || !node) {
        if (item) HeapFree(GetProcessHeap(), 0, item);
        if (node) HeapFree(GetProcessHeap(), 0, node);
        SecureZeroMemory(&message, sizeof(message));
        return fail(ERROR_NOT_ENOUGH_MEMORY);
    }
    BYTE *cursor = (BYTE *)(item + 1);
    item->TargetName = (LPWSTR)cursor; memcpy(cursor, name, target_bytes); cursor += target_bytes;
    if (header.user) { item->UserName = (LPWSTR)cursor; memcpy(cursor, data, header.user); cursor += header.user; data += header.user; }
    if (header.comment) { item->Comment = (LPWSTR)cursor; memcpy(cursor, data, header.comment); cursor += header.comment; data += header.comment; }
    if (header.alias) { item->TargetAlias = (LPWSTR)cursor; memcpy(cursor, data, header.alias); cursor += header.alias; data += header.alias; }
    if (header.blob) { item->CredentialBlob = cursor; memcpy(cursor, data, header.blob); }
    item->Type = CRED_TYPE_GENERIC; item->Flags = header.flags; item->Persist = header.persist;
    item->CredentialBlobSize = header.blob; item->LastWritten = header.written;
    node->value = item; node->size = sizeof(*item) + payload;
    AcquireSRWLockExclusive(&allocation_lock); node->next = allocations; allocations = node; ReleaseSRWLockExclusive(&allocation_lock);
    SecureZeroMemory(&message, sizeof(message));
    *out = item;
    return TRUE;
}

static BOOL WINAPI delete_credential(LPCWSTR name, DWORD type, DWORD flags) {
    if (!selected(name, type)) {
        typedef BOOL (WINAPI *function)(LPCWSTR, DWORD, DWORD);
        return ((function)nb_registry_trampoline(bindings[2].original))(name, type, flags);
    }
    if (flags) return fail(ERROR_INVALID_PARAMETER);
    nb_message message = {0};
    unsigned status = exchange(NB_CREDENTIAL_DELETE, name, &message);
    return status ? fail(status == ERROR_FILE_NOT_FOUND ? ERROR_NOT_FOUND : status) : TRUE;
}

static VOID WINAPI free_credential(PVOID buffer) {
    AcquireSRWLockExclusive(&allocation_lock);
    allocation **link = &allocations;
    while (*link && (*link)->value != buffer) link = &(*link)->next;
    allocation *found = *link;
    if (found) *link = found->next;
    ReleaseSRWLockExclusive(&allocation_lock);
    if (found) {
        SecureZeroMemory(buffer, found->size);
        HeapFree(GetProcessHeap(), 0, buffer); HeapFree(GetProcessHeap(), 0, found);
    } else {
        typedef VOID (WINAPI *function)(PVOID);
        ((function)nb_registry_trampoline(bindings[3].original))(buffer);
    }
}

typedef struct { BYTE *memory; size_t used; } credential_block;
#define ENUMERATION_LIMIT (16u * 1024u * 1024u)

static void *block_add(credential_block *block, const void *source, size_t size) {
    size_t alignment = sizeof(void *);
    size_t start = (block->used + alignment - 1) & ~(alignment - 1);
    if (start > ENUMERATION_LIMIT || size > ENUMERATION_LIMIT - start) {
        block->used = ENUMERATION_LIMIT + 1u;
        return NULL;
    }
    block->used = start + size;
    if (!block->memory) return NULL;
    void *result = block->memory + start;
    if (source && size) memcpy(result, source, size);
    return result;
}

static void *block_string(credential_block *block, LPCWSTR value) {
    return value ? block_add(block, value, string_bytes(value)) : NULL;
}

static void copy_credential(credential_block *block, PCREDENTIALW source, PCREDENTIALW *slot) {
    PCREDENTIALW item = block_add(block, source, sizeof(*source));
    LPWSTR target = block_string(block, source->TargetName);
    LPWSTR comment = block_string(block, source->Comment);
    LPWSTR alias = block_string(block, source->TargetAlias);
    LPWSTR user = block_string(block, source->UserName);
    LPBYTE blob = source->CredentialBlobSize ? block_add(block, source->CredentialBlob, source->CredentialBlobSize) : NULL;
    PCREDENTIAL_ATTRIBUTEW attrs = source->AttributeCount ?
        block_add(block, source->Attributes, (size_t)source->AttributeCount * sizeof(*attrs)) : NULL;
    for (DWORD i = 0; i < source->AttributeCount && block->used <= ENUMERATION_LIMIT; i++) {
        LPWSTR keyword = block_string(block, source->Attributes[i].Keyword);
        LPBYTE value = source->Attributes[i].ValueSize ?
            block_add(block, source->Attributes[i].Value, source->Attributes[i].ValueSize) : NULL;
        if (block->memory && attrs) { attrs[i].Keyword = keyword; attrs[i].Value = value; }
    }
    if (block->memory && item) {
        item->TargetName = target; item->Comment = comment; item->TargetAlias = alias;
        item->UserName = user; item->CredentialBlob = blob; item->Attributes = attrs;
        *slot = item;
    }
}

static int filter_matches(LPCWSTR filter, LPCWSTR name) {
    if (!filter) return 1;
    const wchar_t *star = wcschr(filter, L'*');
    if (!star) return !_wcsicmp(filter, name);
    return !_wcsnicmp(filter, name, (size_t)(star - filter));
}

static BOOL WINAPI enumerate_credential_w(LPCWSTR filter, DWORD flags, DWORD *count, PCREDENTIALW **out) {
    typedef BOOL (WINAPI *function)(LPCWSTR, DWORD, DWORD *, PCREDENTIALW **);
    function original = (function)nb_registry_trampoline(bindings[7].original);
    if (!includes_selected(filter)) return original(filter, flags, count, out);
    if (!count || !out) return fail(ERROR_INVALID_PARAMETER);
    if (flags) return fail(ERROR_NOT_SUPPORTED);
    *count = 0; *out = NULL;
    DWORD host_count = 0;
    PCREDENTIALW *host = NULL;
    if (!original(filter, flags, &host_count, &host)) {
        DWORD error = GetLastError();
        if (error != ERROR_NOT_FOUND) return fail(error);
    }
    PCREDENTIALW local[32] = {0};
    unsigned local_count = 0;
    DWORD status = 0;
    for (unsigned i = 0; i < target_count; i++) {
        if (!filter_matches(filter, targets[i])) continue;
        PCREDENTIALW item = NULL;
        if (read_credential(targets[i], CRED_TYPE_GENERIC, 0, &item)) local[local_count++] = item;
        else if (GetLastError() != ERROR_NOT_FOUND) { status = GetLastError(); break; }
    }
    size_t total = local_count;
    for (DWORD i = 0; !status && i < host_count; i++)
        if (!selected(host[i]->TargetName, host[i]->Type)) total++;
    if (!status && total > 8192) status = ERROR_NOT_ENOUGH_MEMORY;
    if (!status && !total) status = ERROR_NOT_FOUND;
    credential_block block = {0};
    PCREDENTIALW *result = NULL;
    allocation *node = NULL;
    if (!status) {
        block_add(&block, NULL, total * sizeof(PCREDENTIALW));
        for (DWORD i = 0; i < host_count && block.used <= ENUMERATION_LIMIT; i++)
            if (!selected(host[i]->TargetName, host[i]->Type)) copy_credential(&block, host[i], NULL);
        for (unsigned i = 0; i < local_count && block.used <= ENUMERATION_LIMIT; i++) copy_credential(&block, local[i], NULL);
        if (block.used > ENUMERATION_LIMIT) status = ERROR_NOT_ENOUGH_MEMORY;
    }
    if (!status) {
        size_t bytes = block.used;
        block.memory = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, bytes);
        node = HeapAlloc(GetProcessHeap(), 0, sizeof(*node));
        if (!block.memory || !node) status = ERROR_NOT_ENOUGH_MEMORY;
        else {
            block.used = 0;
            result = block_add(&block, NULL, total * sizeof(PCREDENTIALW));
            size_t index = 0;
            for (DWORD i = 0; i < host_count; i++)
                if (!selected(host[i]->TargetName, host[i]->Type)) copy_credential(&block, host[i], &result[index++]);
            for (unsigned i = 0; i < local_count; i++) copy_credential(&block, local[i], &result[index++]);
            node->value = block.memory; node->size = bytes;
            AcquireSRWLockExclusive(&allocation_lock); node->next = allocations; allocations = node; ReleaseSRWLockExclusive(&allocation_lock);
            *out = result; *count = (DWORD)total;
        }
    }
    if (host) ((VOID (WINAPI *)(PVOID))nb_registry_trampoline(bindings[3].original))(host);
    for (unsigned i = 0; i < local_count; i++) free_credential(local[i]);
    if (status) {
        if (block.memory) HeapFree(GetProcessHeap(), 0, block.memory);
        if (node) HeapFree(GetProcessHeap(), 0, node);
        return fail(status);
    }
    return TRUE;
}

unsigned nb_credentials_initialize(void) {
    if (nb_capture) return 0;
    wchar_t root[32768], path[32768];
    DWORD length = GetEnvironmentVariableW(L"NTBOX_BUNDLE_ROOT", root, 32768);
    if (!length || length >= 32768 || length + 24 >= 32768) return ERROR_INVALID_PARAMETER;
    swprintf(path, 32768, L"%ls\\.ntbox\\credentials.bin", root);
    FILE *file = _wfopen(path, L"rb");
    if (!file) return ERROR_FILE_NOT_FOUND;
    DWORD header[3];
    BYTE plan_hash[32], launch_header[40];
    int ok = fread(header, 1, sizeof(header), file) == sizeof(header) &&
        header[0] == 0x314b424e && header[1] <= 32;
    if (ok) ok = fread(plan_hash, 1, sizeof(plan_hash), file) == sizeof(plan_hash);
    if (ok) {
        target_count = header[1];
        ok = fread(targets, sizeof(targets[0]), target_count, file) == target_count && fgetc(file) == EOF;
        for (unsigned i = 0; ok && i < target_count; i++) ok = targets[i][0] && !targets[i][127];
        DWORD crc = crc32(0xffffffffu, &header[1], sizeof(header[1]));
        crc = crc32(crc, targets, target_count * sizeof(targets[0])) ^ 0xffffffffu;
        if (crc != header[2]) ok = 0;
    }
    fclose(file);
    if (!ok) return ERROR_INVALID_DATA;
    swprintf(path, 32768, L"%ls\\.ntbox\\launch.bin", root);
    file = _wfopen(path, L"rb");
    if (!file) return ERROR_FILE_NOT_FOUND;
    ok = fread(launch_header, 1, sizeof(launch_header), file) == sizeof(launch_header) &&
        !memcmp(launch_header, "NBL1", 4) && !memcmp(plan_hash, launch_header + 8, 32);
    fclose(file);
    if (!ok) return ERROR_INVALID_DATA;
    if (!target_count) return 0;
    length = GetEnvironmentVariableW(L"NTBOX_PIPE", pipe_name, 128);
    if (!length || length >= 128 || nb_session_from_environment(session)) return ERROR_INVALID_PARAMETER;
    return 0;
}
