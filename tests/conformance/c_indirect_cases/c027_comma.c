// The comma operator: the right operand is the value.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    return (g, f)(1) < 0; /*@ f */
}
