struct S; _Atomic(struct S *) a;
void f(void) { __c11_atomic_fetch_add(&a, 1, 0); }
