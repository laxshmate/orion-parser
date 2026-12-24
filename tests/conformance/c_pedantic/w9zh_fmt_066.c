
#pragma GCC diagnostic ignored "-Wformat"
int printf(const char *, ...);  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  printf(&"x%.3p"[1], (void *)p); printf(__extension__ "%1$p", p + 1, p + 1); }
