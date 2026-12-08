// The callee is a conditional expression.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(int argc, char **argv)
{
    return (argc > 5 ? f : g)(1) < 0; /*@ f g */
}
