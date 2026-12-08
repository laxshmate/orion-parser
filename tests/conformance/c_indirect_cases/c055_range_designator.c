// A GNU range designator.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static fn_t table[4] = { [0 ... 2] = f, [3] = g };
int main(void)
{
    return table[1](1) + table[3](2) < 0; /*@ f g */
}
