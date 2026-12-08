// A comparator that calls the functions it is sorting: its parameters come from the library.
#include <stdlib.h>
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int ret;
static int cmp(const void *p, const void *q)
{
    fn_t x = *(fn_t *)p;
    ret += x(1); /*@~ */
    return (x == a) - (*(fn_t *)q == a);
}
int main(void)
{
    fn_t t[2] = { a, b };
    qsort(t, 2, sizeof t[0], cmp);
    return ret < 0;
}
