
#pragma clang diagnostic warning "-Wincompatible-library-redeclaration"
int printf(const char *s, ...) { return 0; }  void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  
#pragma clang diagnostic warning "-Weverything"
printf("%2$p %1$d", p); }
