// An integer made into a function pointer: the set is not closed.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static unsigned long addr;
int main(void)
{
    fn_t p;
    addr = (unsigned long)f;
    p = (fn_t)addr;
    return p(1) < 0; /*@~ */
}
