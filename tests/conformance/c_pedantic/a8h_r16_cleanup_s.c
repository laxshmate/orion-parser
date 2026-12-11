void release(void (**p)(void));
void f(void) { void (*fp)(int) __attribute__((cleanup(release))); }
