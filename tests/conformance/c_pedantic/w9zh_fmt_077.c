
#pragma GCC diagnostic warning "-Wincompatible-library-redeclaration"
void printf(const char *, ...); 
#pragma clang diagnostic ignored "-Wincompatible-library-redeclaration"
 void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9];  printf("a" "%s%p", "s"); }
