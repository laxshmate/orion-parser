// memcpy of an array of function pointers: what the source holds flows into the destination.
#include <string.h>
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static fn_t other[1] = { c };
int main(void)
{
    fn_t src[2] = { a, b };
    fn_t dst[2];
    memcpy(dst, src, sizeof src);
    return dst[1](1) < 0; /*@ a b */
}
