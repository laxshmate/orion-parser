void f(void) {
  struct S { int a : 1 + ({ 32; }); };
}
