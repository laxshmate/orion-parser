// A function name assigned to a variable; every assignment of the unit counts (the order of statements is not read).
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    fn_t p = f;
    int r = 0;
    r += p(1); /*@ f g */
    p = g;
    r += p(2); /*@ f g */
    return r < 0;
}
