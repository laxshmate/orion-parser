// A read through a pointer to a function pointer.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    fn_t p = f;
    fn_t q = g;
    fn_t *pp = &p;
    return (*pp)(1) < 0; /*@ f */
}
