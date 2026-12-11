struct S; void f(struct S s); struct S { int v; }; void g(struct S s) { (void)s; }
