/* audit5: GNU designations Clang accepts (reported only under -pedantic): an array designator without `=`
   and the old-style field designator `name:` — the same graph as the written-out forms */
struct P { int x, y; };
struct Q { struct P p; int z[3]; };
int g1(void);
int g2(void);

int a[3] = { [1] 2 };
struct P p = { y: 1, x: 2 };

int f(int n)
{
    int b[4] = { [2] g1(), [0] g2() };
    struct P q = { y: g1(), x: n };
    struct Q r = { p: { y: 3 }, z: { [1] n } };
    int c[8] = { [1 ... 3] g1() };
    return b[0] + q.x + r.z[1] + c[2];
}
