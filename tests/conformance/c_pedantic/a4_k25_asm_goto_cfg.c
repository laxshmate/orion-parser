#include "mk.h"

void f(void)
{
    s1();
    asm goto("" : : : : err);
    s2();
    return;
err:
    s3();
}
