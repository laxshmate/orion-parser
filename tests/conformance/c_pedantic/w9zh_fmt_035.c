int my(const char *, ...) __attribute__((format(gnu_printf, 1, 2)));  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9]; const char s[] = "%2$p %1$d"; 
#pragma GCC diagnostic warning "-Wall"
my(&s[1], p); }
