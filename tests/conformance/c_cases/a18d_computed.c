int f(int);
int g3(int x)
{
    static void *tbl[] = { &&L1, &&L2 };
    int r = 0;
    goto *tbl[x & 1];
L1: r += f(5);
L2: return r;
}
