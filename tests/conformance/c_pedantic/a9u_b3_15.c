void f(void) {
  struct S { int m[({ 2; })]; };
}
