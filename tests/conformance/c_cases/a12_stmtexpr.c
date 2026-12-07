int f(int);
#define SQ(x) ({ int _v = (x); _v * _v; })
int stmtexpr(int a)
{
    int r = ({ int t = f(a); t + f(t); });
    r += SQ(f(r));
    if (({ int q = f(1); q > 0; })) r++;
    while (({ f(2); 0; })) { r--; }
    return ({ switch (r) { case 1: f(3); } r; });
}
