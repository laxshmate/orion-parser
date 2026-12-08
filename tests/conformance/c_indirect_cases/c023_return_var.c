// A returned local variable; the result kept in a variable first.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static fn_t get(void)
{
    fn_t r = f;
    return r;
}
int main(void)
{
    fn_t q = get();
    return q(1) < 0; /*@ f */
}
