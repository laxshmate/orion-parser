// Arguments flow into the parameters of every caller's callee.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static int run(fn_t cb, int v) { return cb(v); /*@ f g */ }
int main(void)
{
    return run(f, 1) + run(g, 2) < 0;
}
