#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wincred.h>
#include <winver.h>
#include <string.h>
#include <wchar.h>
#include <stdio.h>
#ifndef CRED_ENUMERATE_ALL_CREDENTIALS
#define CRED_ENUMERATE_ALL_CREDENTIALS 1
#endif

/* A synthetic generic credential for isolated runtime integration tests. */
int wmain(int argc, wchar_t **argv) {
    DWORD ignored = 0;
    (void)GetFileVersionInfoSizeW(L"ntbox-test-nonexistent.exe", &ignored);
    if (argc != 3) return 2;
    const wchar_t *target = argv[1];
    const wchar_t *operation = argv[2];
    if (wcsncmp(target, L"NTBoxTest:", 10)) return 3;

    if (!wcscmp(operation, L"write-child")) {
        wchar_t executable[32768], command[32768];
        DWORD length = GetModuleFileNameW(NULL, executable, 32768);
        if (!length || length >= 32768) return 14;
        if (swprintf(command, 32768, L"\"%ls\" \"%ls\" write", executable, target) < 0) return 15;
        STARTUPINFOW startup = {0};
        PROCESS_INFORMATION process = {0};
        startup.cb = sizeof(startup);
        if (!CreateProcessW(executable, command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &process)) return 16;
        DWORD wait = WaitForSingleObject(process.hProcess, 15000);
        DWORD code = 17;
        if (wait == WAIT_OBJECT_0) GetExitCodeProcess(process.hProcess, &code);
        CloseHandle(process.hThread);
        CloseHandle(process.hProcess);
        return (int)code;
    }

    if (!wcscmp(operation, L"write") || !wcscmp(operation, L"write-attribute")) {
        static BYTE blob[] = {0, 1, 2, 0, 0xfe, 0xff};
        CREDENTIALW item = {0};
        item.Type = CRED_TYPE_GENERIC;
        item.TargetName = (wchar_t *)target;
        item.UserName = L"ntbox-fixture";
        item.Comment = L"synthetic comment";
        item.TargetAlias = L"synthetic-alias";
        item.Persist = CRED_PERSIST_LOCAL_MACHINE;
        item.CredentialBlob = blob;
        item.CredentialBlobSize = sizeof(blob);
        CREDENTIAL_ATTRIBUTEW attribute = {0};
        if (!wcscmp(operation, L"write-attribute")) {
            attribute.Keyword = L"fixture-attribute";
            attribute.Value = blob;
            attribute.ValueSize = sizeof(blob);
            item.AttributeCount = 1;
            item.Attributes = &attribute;
        }
        return CredWriteW(&item, 0) ? 0 : 4;
    }
    if (!wcscmp(operation, L"read")) {
        PCREDENTIALW item = NULL;
        if (!CredReadW(target, CRED_TYPE_GENERIC, 0, &item))
            return GetLastError() == ERROR_NOT_FOUND ? 10 : 5;
        static const BYTE expected[] = {0, 1, 2, 0, 0xfe, 0xff};
        int valid = item->Type == CRED_TYPE_GENERIC && item->UserName &&
            !wcscmp(item->UserName, L"ntbox-fixture") &&
            item->Comment && !wcscmp(item->Comment, L"synthetic comment") &&
            item->TargetAlias && !wcscmp(item->TargetAlias, L"synthetic-alias") &&
            item->Persist == CRED_PERSIST_LOCAL_MACHINE &&
            item->CredentialBlobSize == sizeof(expected) &&
            !memcmp(item->CredentialBlob, expected, sizeof(expected));
        CredFree(item);
        return valid ? 0 : 6;
    }
    if (!wcscmp(operation, L"delete")) {
        if (CredDeleteW(target, CRED_TYPE_GENERIC, 0)) return 0;
        return GetLastError() == ERROR_NOT_FOUND ? 10 : 7;
    }
    if (!wcscmp(operation, L"unsupported")) {
        DWORD count = 0;
        PCREDENTIALW *entries = NULL;
        if (CredEnumerateW(NULL, CRED_ENUMERATE_ALL_CREDENTIALS, &count, &entries)) {
            CredFree(entries);
            return 8;
        }
        if (GetLastError() != ERROR_NOT_SUPPORTED) return 9;
        char target_a[128];
        if (!WideCharToMultiByte(CP_ACP, 0, target, -1, target_a, sizeof(target_a), NULL, NULL)) return 11;
        PCREDENTIALA item = NULL;
        if (CredReadA(target_a, CRED_TYPE_GENERIC, 0, &item)) {
            CredFree(item);
            return 12;
        }
        if (GetLastError() != ERROR_NOT_SUPPORTED) return 13;
        CREDENTIALW item_w = {0};
        item_w.TargetName = (wchar_t *)target;
        item_w.Type = CRED_TYPE_GENERIC;
        item_w.Persist = CRED_PERSIST_LOCAL_MACHINE;
        if (CredWriteW(&item_w, CRED_PRESERVE_CREDENTIAL_BLOB)) return 23;
        if (GetLastError() != ERROR_NOT_SUPPORTED) return 24;
        if (CredRenameW(target, L"NTBoxTest:renamed", CRED_TYPE_GENERIC, 0)) return 25;
        if (GetLastError() != ERROR_NOT_SUPPORTED) return 26;
        return 0;
    }
    if (!wcscmp(operation, L"enumerate") || !wcscmp(operation, L"enumerate-missing") ||
        !wcscmp(operation, L"enumerate-attribute") ||
        !wcscmp(operation, L"enumerate-filtered")) {
        int missing = !wcscmp(operation, L"enumerate-missing");
        wchar_t filter[130];
        LPCWSTR query = NULL;
        if (!wcscmp(operation, L"enumerate-filtered")) {
            if (swprintf(filter, 130, L"%ls*", target) < 0) return 21;
            query = filter;
        }
        DWORD count = 0;
        PCREDENTIALW *entries = NULL;
        if (!CredEnumerateW(query, 0, &count, &entries))
            return missing && GetLastError() == ERROR_NOT_FOUND ? 0 : 18;
        unsigned matches = 0;
        static const BYTE expected[] = {0, 1, 2, 0, 0xfe, 0xff};
        for (DWORD i = 0; i < count; i++) {
            if (entries[i]->Type == CRED_TYPE_GENERIC && !_wcsicmp(entries[i]->TargetName, target)) {
                if (entries[i]->CredentialBlobSize != sizeof(expected) ||
                    memcmp(entries[i]->CredentialBlob, expected, sizeof(expected))) {
                    CredFree(entries);
                    return 19;
                }
                if (!wcscmp(operation, L"enumerate-attribute") &&
                    (entries[i]->AttributeCount != 1 || !entries[i]->Attributes ||
                     wcscmp(entries[i]->Attributes[0].Keyword, L"fixture-attribute") ||
                     entries[i]->Attributes[0].ValueSize != sizeof(expected) ||
                     memcmp(entries[i]->Attributes[0].Value, expected, sizeof(expected)))) {
                    CredFree(entries);
                    return 22;
                }
                matches++;
            }
        }
        CredFree(entries);
        return matches == (unsigned)(missing ? 0 : 1) ? 0 : 20;
    }
    return 2;
}
