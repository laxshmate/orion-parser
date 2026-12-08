// A block from malloc used as an array of function pointers.
#include <stdlib.h>
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
int main(void)
{
    fn_t *h = malloc(2 * sizeof(fn_t));
    int r;
    h[0] = a;
    h[1] = b;
    r = h[0](1); /*@ a b */
    free(h);
    return r < 0;
}
