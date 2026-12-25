#include <stdio.h>
void f(int *p) { __extension__ printf("%p", p); }
