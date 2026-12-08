// A struct inside a struct, initialized with nested braces.
typedef int (*fn_t)(int);
struct inner { fn_t f; };
struct outer { int id; struct inner in; };
static int a(int x) { return x + 1; }
int main(void)
{
    struct outer o = { 1, { a } };
    return o.in.f(1) < 0; /*@ a */
}
