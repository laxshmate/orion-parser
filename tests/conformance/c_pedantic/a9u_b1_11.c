void f(void) {
  enum { N = sizeof(struct { int a : ({ 33; }); }) };
}
