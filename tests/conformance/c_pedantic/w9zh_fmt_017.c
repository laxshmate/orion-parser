int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
#include <stdint.h>
void f(uintptr_t p) { printf("%p", p); }
