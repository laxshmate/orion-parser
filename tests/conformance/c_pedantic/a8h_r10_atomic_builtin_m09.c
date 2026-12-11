_Bool b;
int f(void) { return __atomic_fetch_add(&b, 1, 0); }
