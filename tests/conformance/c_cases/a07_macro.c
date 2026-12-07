#include "a07_helper.h"
#define SWAP(a, b) do { int t_ = (a); (a) = (b); (b) = t_; } while (0)
#define CALL2(f, x) (f(x) + f(x))
#define DEF(n) int fn_##n(void) { return n + base(); }
#define max(a, b) ((a) > (b) ? (a) : (b))

int base(void) { return 1; }
DEF(1)
DEF(2)
int (max)(int a, int b) { return a > b ? a : b; }

/* 呼び出しを並べる関数 */
int macro_user(int x, int y)
{
    SWAP(x, y);
    int r = CALL2(base, ) + fn_1() + fn_2();
    r += max(x, y) + (max)(x, y);
    r += helper_inline(x);
#ifdef NOT_DEFINED
    r += never_called();
#else
    r += base();
#endif
    return r;
}
