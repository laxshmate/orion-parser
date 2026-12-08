// An array of structs, each with a function array.
typedef int (*fn_t)(int);
struct bank { const char *name; fn_t fns[2]; };
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
static const struct bank banks[] = { { "x", { a, b } }, { "y", { c, a } } };
int main(void)
{
    return banks[1].fns[0](1) < 0; /*@ a b c */
}
