// A static table of functions, indexed.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static int d(int x) { return x + 4; }
static const fn_t table[] = { a, b, c };
int main(void)
{
    int r = 0, i;
    for (i = 0; i < 3; i++)
        r += table[i](i); /*@ a b c */
    return r < 0;
}
