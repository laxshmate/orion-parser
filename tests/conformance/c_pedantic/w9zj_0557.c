int printf(const char *, ...); void f(int *p) { int a[sizeof(int[printf("%p", p)])]; printf("%p", p); }
