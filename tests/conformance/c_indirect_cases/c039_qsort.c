// qsort calls the comparator from the library; the user's own call goes through a variable.
#include <stdlib.h>
typedef int (*cmp_t)(const void *, const void *);
static int by_value(const void *a, const void *b) { return *(const int *)a - *(const int *)b; }
static int by_reverse(const void *a, const void *b) { return *(const int *)b - *(const int *)a; }
int main(void)
{
    int v[4] = { 3, 1, 4, 2 };
    cmp_t c = by_value;
    int r;
    qsort(v, 4, sizeof v[0], c);
    r = c(&v[0], &v[1]); /*@ by_value */
    qsort(v, 4, sizeof v[0], by_reverse);
    return r > 100;
}
