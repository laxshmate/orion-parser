// A global set by a function and called by another.
typedef int (*fn_t)(int);
static fn_t hook;
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static void set_hook(fn_t h) { hook = h; }
static int fire(int v) { return hook ? hook(v) : 0; /*@ f g */ }
int main(void)
{
    int r;
    set_hook(f);
    r = fire(1);
    set_hook(g);
    r += fire(2);
    return r < 0;
}
