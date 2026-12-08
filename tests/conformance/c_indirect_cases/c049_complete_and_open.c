// One complete site and one site that is not closed, in one function.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static unsigned long raw;
int main(void)
{
    fn_t p = f, q;
    int r = p(1); /*@ f */
    raw = (unsigned long)g;
    q = (fn_t)raw;
    r += q(2); /*@~ */
    return r < 0;
}
