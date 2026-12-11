_Atomic struct S { int x; } a;
void f(void) { __c11_atomic_exchange(&a, 1, 0); }
