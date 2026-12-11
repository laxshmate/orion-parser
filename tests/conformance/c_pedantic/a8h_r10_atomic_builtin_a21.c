int a;
_Bool f(void) { long e = 0; return __atomic_compare_exchange_n(&a, &e, 1, 0, 0, 0); }
