#include <stdio.h>
#define P(p) printf("%p", p)
#pragma clang diagnostic ignored "-Wpedantic"
void f(int *p) { P(p); }
