// An array of pointers to arrays of functions.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static fn_t t1[] = { a, b };
static fn_t t2[] = { c };
static fn_t *tabs[] = { t1, t2 };
int main(void)
{
    return tabs[1][0](1) < 0; /*@ a b c */
}
