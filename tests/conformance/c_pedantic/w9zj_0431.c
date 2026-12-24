int printf(const char *, ...); __extension__ int x = sizeof(printf("%p", &x)); void f(int *p) { printf("%p", p); }
