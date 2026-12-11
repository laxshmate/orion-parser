_Atomic struct S { int x; } a;
void f(void) { struct S v; __c11_atomic_store(&a, v, 0); }
