void f(void) {
  struct S { int a : ({ 33; }); };
}
