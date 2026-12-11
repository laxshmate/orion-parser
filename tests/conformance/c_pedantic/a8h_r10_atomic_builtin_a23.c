int a;
_Bool f(void) { int e = 0; return __atomic_compare_exchange(&a, &e, 1, 0, 0, 0); }
