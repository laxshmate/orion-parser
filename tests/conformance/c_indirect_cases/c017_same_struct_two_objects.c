// Two objects of one struct type share the container (field-based): both functions are candidates.
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    struct ops a, b;
    a.cb = f;
    b.cb = g;
    return a.cb(1) < 0; /*@ f g */
}
