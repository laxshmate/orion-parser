// An array of arrays is one container.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static int d(int x) { return x + 4; }
static fn_t t[2][2] = { { a, b }, { c, d } };
int main(void)
{
    int i, j, r = 0;
    for (i = 0; i < 2; i++)
        for (j = 0; j < 2; j++)
            r += t[i][j](r); /*@ a b c d */
    return r < 0;
}
