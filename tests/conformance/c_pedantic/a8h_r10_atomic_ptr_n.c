void g(volatile _Atomic int *);
void h(_Atomic int *p) { g(p); }
