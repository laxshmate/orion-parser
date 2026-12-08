// Designated initializers of an array.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static fn_t table[4] = { [2] = a, [0] = b };
int main(void)
{
    return table[0](1) + table[2](1) < 0; /*@ a b */
}
