// GNU `a ?: b`.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static fn_t chosen = g;
int main(void)
{
    return (chosen ?: f)(1) < 0; /*@ f g */
}
