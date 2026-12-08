// Callbacks registered into a static array through a function.
typedef int (*fn_t)(int);
static fn_t handlers[4];
static int count;
static void reg(fn_t h) { handlers[count++] = h; }
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
int main(void)
{
    int i, r = 0;
    reg(a);
    reg(b);
    for (i = 0; i < count; i++)
        r += handlers[i](i); /*@ a b */
    return r < 0;
}
