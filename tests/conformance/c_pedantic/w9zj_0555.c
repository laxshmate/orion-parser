int printf(const char *, ...); void f(int *p) { int a[({ printf("%p", p); 1; })]; }
