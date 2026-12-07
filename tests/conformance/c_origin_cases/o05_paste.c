int f(int); int g(int); int h(int, int); void v(void);
int fn_one(int); int fn_two(int);
#define FN(n) fn_##n
#define CALLN(n, a) fn_##n(a)
int t(int a) {
    return FN(one)(a) + CALLN(two, a) + FN(one)(CALLN(one, a));
}
