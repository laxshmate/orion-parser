// A local array filled by assignments, then indexed.
typedef int (*fn_t)(int);
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
int main(void)
{
    fn_t t[2];
    t[0] = a;
    t[1] = b;
    return t[1](1) < 0; /*@ a b */
}
