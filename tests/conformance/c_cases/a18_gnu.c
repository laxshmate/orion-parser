int f(int);
int gnu(int x)
{
    int r = x ?: f(1);
    r += f(2) ?: 3;
    switch (x) { case 1 ... 3: r++; break; default: break; }
    __typeof__(f(4)) v = 0;
    r += v;
    static void *tbl[] = { &&L1, &&L2 };
    goto *tbl[x & 1];
L1: r += f(5);
L2: return r;
}
