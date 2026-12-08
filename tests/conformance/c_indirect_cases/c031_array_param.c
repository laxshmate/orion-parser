// An array handed to a function that fills it.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static void fill(fn_t *t) { t[0] = a; t[1] = b; }
int main(void)
{
    fn_t t[2];
    fill(t);
    return t[1](1) < 0; /*@ a b */
}
