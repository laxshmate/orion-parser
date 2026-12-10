struct S { int a; }; void f(void){ struct S { int b; } s; union S *u; }
