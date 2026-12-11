void g(void (*)(_Atomic int));
void f(_Atomic int);
void h(void) { g(f); }
