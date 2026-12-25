
#pragma GCC diagnostic warning "-Wpedantic"
int printf(const char *s, ...) { return 0; }  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  printf("%lp", n ? p : 0, p, p); printf("%y%p", q, p); }
