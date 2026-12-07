/* Loader entry only. Registry instances are explicitly allocated by callers. */
int __stdcall DllMain(void *module, unsigned long reason, void *reserved) {
    (void)module; (void)reason; (void)reserved;
    return 1;
}
