// A function that takes a function pointer and returns another one.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static fn_t compose(fn_t a, fn_t b) { return b ? b : a; }
int main(void)
{
    return compose(f, g)(1) < 0; /*@ f g */
}
