// bsearch calls the comparator; its result points into the array of function pointers.
#include <stdlib.h>
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int key_cmp(const void *k, const void *e) { return *(const int *)k - (int)(long)(*(fn_t *)e == a ? 1 : 2); }
static fn_t table[] = { a, b };
int main(void)
{
    int key = 2;
    fn_t *found = bsearch(&key, table, 2, sizeof table[0], key_cmp);
    return found ? (*found)(1) < 0 : 0; /*@ a b */
}
