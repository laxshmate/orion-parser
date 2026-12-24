int snprintf(char *, int, const char *, ...);  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  snprintf(b, 9, "%p
", p); }
