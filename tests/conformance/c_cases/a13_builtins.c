#include <stdarg.h>
#include <stddef.h>
int f(int);
struct S { int a; int b[3]; };
int vsum(int n, ...)
{
    va_list ap;
    va_start(ap, n);
    int s = 0;
    for (int i = 0; i < n; i++) s += va_arg(ap, int);
    va_end(ap);
    if (__builtin_expect(s > 0, 1)) s += f(0);
    s += __builtin_constant_p(f(1));
    s += (int)__builtin_offsetof(struct S, b[1]);
    s += __builtin_choose_expr(1, f(2), f(3));
    s += __builtin_types_compatible_p(int, long);
    int at = 0;
    s += __atomic_load_n(&at, 0);
    s += __builtin_abs(f(4));
    if (!s) __builtin_unreachable();
    return s;
}
