// A function pointer kept in a static local variable.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static int step(int first)
{
    static fn_t last;
    int r = 0;
    if (last)
        r = last(1); /*@ f g */
    last = first ? f : g;
    return r;
}
int main(void)
{
    return step(1) + step(0) < 0;
}
