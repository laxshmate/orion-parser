#include <stdio.h>
#define P(p) _Pragma("clang diagnostic push") _Pragma("clang diagnostic ignored \"-Wformat-pedantic\"") printf("%p", p); _Pragma("clang diagnostic pop")
void f(int *p) { P(p) }
