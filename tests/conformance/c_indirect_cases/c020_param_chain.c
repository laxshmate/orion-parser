// A parameter handed on through two functions.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int inner(fn_t c, int v) { return c(v); /*@ f */ }
static int outer(fn_t c, int v) { return inner(c, v + 1); }
int main(void)
{
    return outer(f, 1) < 0;
}
