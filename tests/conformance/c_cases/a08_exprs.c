int f(int);
int g(int);
int h(void);
int exprs(int a)
{
    int r = (f(1), g(2));
    r += a ? f(3) : g(4);
    r += a && f(5) || g(6);
    r += sizeof(f(7));
    r += sizeof f(8);
    r += _Alignof(int);
    r += __alignof__(g(9));
    r += _Generic(h(), int: f(10), long: g(11), default: f(12));
    r += _Generic(a, int: 1, default: g(13));
    r += f(g(f(14)));
    return r;
}
