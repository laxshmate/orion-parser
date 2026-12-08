// &f and f are the same function pointer.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
int main(void)
{
    fn_t p = &f;
    fn_t q;
    q = &f;
    return p(1) + q(2) < 0; /*@ f */
}
