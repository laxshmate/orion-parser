
#pragma clang diagnostic warning "-Wpedantic"
int printf(const char *restrict, ...); 
#pragma clang diagnostic fatal "-Wpedantic"
 void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  printf(&"x%#p"[1], c); }
