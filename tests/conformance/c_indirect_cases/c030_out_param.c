// A function pointer handed back through an out parameter.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static void lookup(fn_t *out) { *out = f; }
int main(void)
{
    fn_t p = 0;
    lookup(&p);
    return p(1) < 0; /*@ f */
}
