/* audit5: Clang folds const objects where GNU mode accepts a folded constant (case values, enumerators,
   bit widths); shifts and overflow keep Clang's values */
const int k = 2;
static const int sk = 3;
enum { A = 1 << 31, B = 1 << 32, C = 1 << -1, D = 5 >> -1, E = 0x7fffffff + 1, F = k + sk };
struct S { int a : k; unsigned b : sk + 1; };

int s1(void);
int s2(void);
int s3(void);

int f(int a)
{
    const int j = 4;
    switch (a) {
    case k: return s1();
    case j: return s2();
    case F + 1: return 3;
    }
    switch (2) { case k: s1(); break; default: s2(); }
    if (j) s3();
    return 0;
}
