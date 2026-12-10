struct S { int a; }; _Atomic(struct S) *p; int f(void){ return p->a; }
