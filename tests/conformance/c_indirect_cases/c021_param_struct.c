// A struct holding the function is passed by pointer.
typedef int (*fn_t)(int);
struct ops { fn_t cb; };
static int f(int x) { return x + 1; }
static int run(struct ops *o, int v) { return o->cb(v); /*@ f */ }
int main(void)
{
    struct ops s = { f };
    return run(&s, 1) < 0;
}
