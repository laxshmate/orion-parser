void g(_Atomic int *);
void h(const _Atomic int *p) { g(p); }
