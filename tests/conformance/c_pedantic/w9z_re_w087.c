void c(a) char *a; { } void f(void) { int x __attribute__((cleanup(c))); }
