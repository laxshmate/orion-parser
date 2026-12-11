enum E { X } a;
int f(void) { return __sync_fetch_and_or(&a, 1); }
