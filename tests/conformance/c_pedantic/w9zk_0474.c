#include <stdio.h>
void f(int *p) { fprintf(stdout, "%p", (void *)p); printf("%p", (char *)p); }
