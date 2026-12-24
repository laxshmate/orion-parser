
#pragma clang diagnostic warning "-Wformat"
void scanf(const char *, ...); 
#pragma clang diagnostic ignored "-Wall"
 void f(int n, int *p, char *q, void *v, const void *cv, int **pp, char c, int arr[3]) { char b[9]; static const char *const s = "%p
"; scanf(n ? "%-5p" : "%d", n ? p : 0, q); scanf(s + 1, p, n ? p : 0); }
