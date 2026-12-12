void f(void) {
  struct S { char a : ({ int t = 9; t; }); };
}
