// An array member of a struct, initialized with elided braces and indexed.
typedef int (*fn_t)(int);
struct set { int n; fn_t t[2]; };
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
int main(void)
{
    struct set w = { 2, { a, b } };
    int i, r = 0;
    for (i = 0; i < w.n; i++)
        r += w.t[i](i); /*@ a b */
    return r < 0;
}
