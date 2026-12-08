// Positional and designated initializers of a struct.
typedef int (*fn_t)(int);
struct ops { int id; fn_t cb; };
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    struct ops a = { 1, f };
    struct ops b = { .cb = g, .id = 2 };
    return a.cb(1) + b.cb(2) < 0; /*@ f g */
}
