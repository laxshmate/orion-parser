#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <ctype.h>
#include <limits.h>
struct S { int a; int b; };
int f(int);
int t(int n, ...) {
    va_list ap;
    va_start(ap, n);
    int x = va_arg(ap, int);
    va_end(ap);
    assert(f(x) > 0);
    errno = 0;
    if (errno) return INT_MAX;
    size_t o = offsetof(struct S, b);
    char *p = NULL;
    int c = getc(stdin);
    putc(c, stdout);
    if (isdigit(c)) return f((int)o);
    return p == NULL;
}
