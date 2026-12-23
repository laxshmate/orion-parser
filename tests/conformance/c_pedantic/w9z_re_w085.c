void c(int *); void c(a) int *a; { } void f(void) { int x __attribute__((cleanup(c))); }
