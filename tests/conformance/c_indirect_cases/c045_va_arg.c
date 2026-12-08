// A function pointer taken from a variable argument list.
#include <stdarg.h>
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int call_first(int n, ...)
{
    va_list ap;
    fn_t p;
    int r;
    va_start(ap, n);
    p = va_arg(ap, fn_t);
    r = p(n); /*@~ */
    va_end(ap);
    return r;
}
int main(void)
{
    return call_first(1, f) < 0;
}
