// A function that returns a function pointer.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static fn_t pick(int n) { return n ? f : g; }
int main(void)
{
    return pick(1)(1) + pick(0)(2) < 0; /*@ f g */
}
