enum { E };
void f(void) { int x __attribute__((cleanup(E))); }
