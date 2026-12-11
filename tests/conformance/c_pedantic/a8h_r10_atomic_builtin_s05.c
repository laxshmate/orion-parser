struct S { char c[3]; } a;
int f(void) { return __sync_fetch_and_add(&a, 1); }
