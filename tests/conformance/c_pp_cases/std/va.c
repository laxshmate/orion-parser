#define V(...) v(__VA_ARGS__)
#define N(a, ...) n(a, ## __VA_ARGS__)
#define G(args...) g(args)
#define O(a, ...) o(a __VA_OPT__(,) __VA_ARGS__)
#define Z(...) z(, ## __VA_ARGS__)
#define E(x) [x]
V() V(1) V(1,2) N(1) N(1,) N(1,2) G() G(1,2) O(1) O(1,2) Z() Z(1) E()
#if 0x7fffffffffffffffLL > 0
ll
#endif
#if 0b101 == 5
bin
#endif
long long x = 1LL;
$dollar
