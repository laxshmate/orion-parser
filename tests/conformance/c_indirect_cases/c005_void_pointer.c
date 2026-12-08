// A function pointer that goes through void * and comes back.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int run(void *ud, int v)
{
    return ((fn_t)ud)(v); /*@ f */
}
int main(void)
{
    void *v = (void *)f;
    fn_t q = (fn_t)v;
    return q(1) + run((void *)f, 2) < 0; /*@ f */
}
