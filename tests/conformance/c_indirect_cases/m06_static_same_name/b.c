#include "lib.h"
typedef int (*fn_t)(int);
static int h(int x) { return x + 2; }
int run_b(int v)
{
    fn_t p = h;
    return p(v); /*@ b.c:h */
}
