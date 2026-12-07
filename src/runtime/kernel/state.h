#ifndef NTBOX_STATE_H
#define NTBOX_STATE_H
#include "registry.h"
unsigned nb_save_file(nb_registry*, const wchar_t*, const unsigned char profile[32]);
unsigned nb_load_file(const wchar_t*, const unsigned char profile[32], nb_registry**);
#endif
