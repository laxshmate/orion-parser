// A conditional expression as the value.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(int argc, char **argv)
{
    fn_t p = argc > 5 ? f : g;
    return p(1) < 0; /*@ f g */
}
