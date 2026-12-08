// Two struct types with the same member name are two containers.
typedef int (*fn_t)(int);
struct A { fn_t cb; };
struct B { fn_t cb; };
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
int main(void)
{
    struct A a = { f };
    struct B b = { g };
    int r = a.cb(1); /*@ f */
    r += b.cb(2); /*@ g */
    return r < 0;
}
