int a;
_Bool f(void) { int e = 0, d = 1; return __atomic_compare_exchange(&a, &e, &d, 0, 0, 0); }
