#include <stdio.h>
void f(int *p) { int k = __extension__ ({ printf("%p", p); }); }
