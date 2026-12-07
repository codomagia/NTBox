#ifndef NTBOX_WIN_PLATFORM_H
#define NTBOX_WIN_PLATFORM_H
/* Minimal Windows ABI surface, isolated from registry semantics. No CRT/SDK
 * dependency. ULONG/DWORD are 32-bit on both supported Windows architectures. */
#include <stddef.h>
#include <stdint.h>
#define WIN_IMPORT __declspec(dllimport)
#define WIN_CALL __stdcall
WIN_IMPORT void *WIN_CALL GetProcessHeap(void);
WIN_IMPORT void *WIN_CALL HeapAlloc(void*, unsigned long, size_t);
WIN_IMPORT int WIN_CALL HeapFree(void*, unsigned long, void*);
WIN_IMPORT void WIN_CALL AcquireSRWLockExclusive(void*);
WIN_IMPORT void WIN_CALL ReleaseSRWLockExclusive(void*);
WIN_IMPORT uint16_t WIN_CALL RtlUpcaseUnicodeChar(uint16_t);
WIN_IMPORT void WIN_CALL ExitProcess(unsigned);
#endif
