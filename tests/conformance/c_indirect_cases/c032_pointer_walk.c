// A pointer that walks a table.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static fn_t table[] = { a, b, 0 };
int main(void)
{
    fn_t *q;
    int r = 0;
    for (q = table; *q; q++)
        r += (*q)(r); /*@ a b */
    return r < 0;
}
