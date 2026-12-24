
#pragma clang diagnostic error "-Wpedantic"
int printf(const char *restrict, ...);  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  
#pragma GCC diagnostic warning "-Wgnu"
printf((char *)"%5p", n); }
