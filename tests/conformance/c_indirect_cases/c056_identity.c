// A function that returns its argument.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static fn_t same(fn_t p) { return p; }
int main(void)
{
    return same(f)(1) + same(g)(2) < 0; /*@ f g */
}
