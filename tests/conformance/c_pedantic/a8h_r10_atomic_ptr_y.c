void g(void (*)(_Atomic int));
void f(int);
void h(void) { g(f); }
