// A write through a pointer to a function pointer.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
int main(void)
{
    fn_t p = 0;
    fn_t *pp = &p;
    *pp = f;
    return p(1) < 0; /*@ f */
}
