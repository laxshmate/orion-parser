void vf(void); void f(void) { _Alignas(vf() + 1) int a[2]; }
