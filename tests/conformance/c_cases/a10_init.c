int f(int);
int g(int);
struct P { int a, b, c; };
struct Q { struct P p; int arr[4]; };
int inits(void)
{
    struct P s1 = { .b = f(1), .a = g(2) };
    int arr[4] = { [2] = f(3), [0] = g(4), f(5) };
    struct P s2 = { .a = f(6), .a = g(7) };
    struct Q q = { .arr[1] = f(8), .p.c = g(9), .p = { f(10) } };
    int *lit = (int[]){ f(11), [3] = g(12) };
    struct P *pp = &(struct P){ .c = f(13), g(14) };
    return s1.a + arr[0] + s2.a + q.p.a + lit[0] + pp->a;
}
