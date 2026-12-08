#include "lib.h"
typedef int (*fn_t)(int);
static int h(int x) { return x + 1; }
int run_a(int v)
{
    fn_t p = h;
    return p(v); /*@ a.c:h */
}
