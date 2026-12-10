struct S{int a;}; void g(struct S *); void f(void){ struct S s; g(&s); g(s); }
