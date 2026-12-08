// The same through a helper that only knows void *.
#include <string.h>
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static void copy(void *d, const void *s, unsigned long n) { memcpy(d, s, n); }
static fn_t unrelated[1] = { b };
int main(void)
{
    fn_t src[1] = { a };
    fn_t dst[1];
    copy(dst, src, sizeof src);
    return dst[0](1) < 0; /*@ a */
}
