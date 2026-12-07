#define V(...) [__VA_ARGS__]
V() V(,) V(,,) V( , ) V(a,(b,c),d)
#define G(fmt, ...) f(fmt, ## __VA_ARGS__)
G(1) G(1,) G(1,2) G(1, 2, 3)
#define G2(fmt, args...) f(fmt, ## args)
G2(1) G2(1,2) G2(1,)
#define N(args...) g(args)
N() N(1,2)
#define O(x, ...) h(x __VA_OPT__(,) __VA_ARGS__)
O(1) O(1,2)
#define M(x, ...) x
M(1)
#define Z(...) z(, ## __VA_ARGS__)
Z() Z(1)
#define W(a, ...) w(a, ##__VA_ARGS__)
W() W(,)
#define EMP
G(1, EMP)
