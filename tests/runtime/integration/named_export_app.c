#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
int main(int argc,char **argv) {
 HMODULE parent=LoadLibraryW(L"trigger_parent.dll");
 if(argc>1 && !strcmp(argv[1],"--expect-missing"))return parent?80:0;
 if(!parent)return 70;
 typedef int (WINAPI *entry)(uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t,double,double);
 entry run=(entry)(uintptr_t)GetProcAddress(parent,"FixtureMain");if(!run)return 76;
 int first=run(11,22,33,44,55,66,1.25,2.5);if(first)return first;
 return run(11,22,33,44,55,66,1.25,2.5);
}
