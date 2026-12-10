struct S{int a;}; struct S g(void); void f(void){ g().a = 1; }
