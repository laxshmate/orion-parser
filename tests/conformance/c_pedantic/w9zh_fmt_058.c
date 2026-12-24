int printf(const char *__restrict, ...) __asm__("foo"); void f(int *p) { printf("%p", p); }
