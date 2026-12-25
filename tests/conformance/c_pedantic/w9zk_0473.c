#include <stdio.h>
#include <stdarg.h>
void f(int *p, va_list a) { vprintf("%p", a); vsnprintf(0, 0, "%p", a); }
