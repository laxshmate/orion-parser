// A cast between function pointer types keeps the function.
typedef int (*fn_t)(int);
typedef void (*other_t)(void);
static int f(int x) { return x + 1; }
int main(void)
{
    other_t o = (other_t)f;
    fn_t p = (fn_t)o;
    return p(1) < 0; /*@ f */
}
