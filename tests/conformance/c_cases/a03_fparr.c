static int f1(int x) { return x; }
static int f2(int x) { return -x; }
static void g(void) {}
void f(void) {}

static int (*ops[2])(int) = { f1, f2 };
struct S { int (*fn)(int); void (*v)(void); };
static struct S gs = { .fn = f1, .v = g };

int dispatch(int i, struct S *ps)
{
    int r = ops[i](i);
    r += ops[0](1) + (*ops[1])(2);
    r += gs.fn(3);
    r += ps->fn(4);
    gs.v();
    {
        void (*f)(void) = g;   /* hides global function f */
        f();                   /* indirect */
    }
    f();                       /* direct again */
    return r;
}
