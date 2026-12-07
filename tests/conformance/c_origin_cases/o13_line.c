int f(int); int g(int); int h(int, int); void v(void);
#define F(x) f(x)
int t(int a) {
#line 100 "virtual.c"
    int r = F(a);
    r += f(1);
#line 200
    return F(r) + g(r);
}
