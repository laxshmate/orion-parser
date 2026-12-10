/* asm operand expressions of every kind clang shows as a GCCAsmStmt child (audit k01-k05, o14, e11, e20, n02, n03) */
typedef int T;
enum { E1 = 1 };
struct P { int a; };
int operands(int a) {
    int r;
    __asm__("" : "=r"(r) : "r"(({ a + 1; })));
    __asm__("" : : "r"(__func__));
    __asm__("" : "=r"(r) : "r"(_Generic(a, int: 1, default: 2)));
    __asm__("" : : "X"(2i));
    __asm__("" : "=r"(r) : "r"(__builtin_choose_expr(1, a, 0)));
    __asm__("" : "=m"((struct P){0}.a));
    __asm__("" : "=r"(r) : "r"(({ int t; __asm__("" : "=r"(t) : "r"(a)); t; })));
    __asm__("" : "=r"(r) : "r"(__extension__ a));
    __asm__("%[E1] %[T]" : [E1] "=r"(r) : [T] "r"(a));
    __asm__("" : "+r,m"(r), "=&r,r"(a));
    return r;
}
