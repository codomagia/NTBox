/* An unrelated export with a registry API's name must remain untouched. */
__declspec(dllexport) long __cdecl RegCloseKey(void *key) { (void)key; return 0x4321; }
