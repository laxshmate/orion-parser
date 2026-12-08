// A struct from malloc.
#include <stdlib.h>
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
int main(void)
{
    struct ops *s = malloc(sizeof *s);
    int r;
    s->cb = f;
    r = s->cb(1); /*@ f */
    free(s);
    return r < 0;
}
