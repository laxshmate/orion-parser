void c(int *); void f(void) { int x __attribute__((cleanup(c))); }
