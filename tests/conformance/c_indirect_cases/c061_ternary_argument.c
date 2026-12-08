// The argument is a conditional expression.
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static int run(fn_t cb) { return cb(1); /*@ f g */ }
int main(int argc, char **argv)
{
    return run(argc > 3 ? f : g) < 0;
}
