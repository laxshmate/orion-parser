void f(int a[sizeof(struct S { int x; })]) { struct S s; (void)s; }
