#include <windows.h>
#include <stdio.h>
#include "module_retry.h"
static unsigned calls,failures,error;
static unsigned attempt(void) {calls++;return calls<=failures?error:0;}
int main(void) {
    calls=0;failures=3;error=ERROR_BAD_LENGTH;
    if(nb_retry_modules(attempt) || calls!=4)return 1;
    calls=0;failures=100;error=ERROR_ACCESS_DENIED;
    if(nb_retry_modules(attempt)!=ERROR_ACCESS_DENIED || calls!=1)return 2;
    calls=0;failures=100;error=ERROR_BAD_LENGTH;
    if(nb_retry_modules(attempt)!=ERROR_BAD_LENGTH || calls!=64)return 3;
    calls=0;failures=0;
    if(nb_retry_modules(attempt) || calls!=1)return 4;
    puts("MODULE RETRY PASS");return 0;
}
