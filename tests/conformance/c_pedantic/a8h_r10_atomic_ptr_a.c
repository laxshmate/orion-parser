struct S { int a; };
void g(volatile void *);
void h(_Atomic struct S *p) { g(p); }
