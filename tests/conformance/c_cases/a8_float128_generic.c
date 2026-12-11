/* audit8 R6: __float128 and mode(TF) in _Generic (x86-64) */
typedef float tf_t __attribute__((mode(TF)));
__float128 q; long double ld; double d;
#define T(x) _Generic((x), double: 4, long double: 6, __float128: 7, default: 9)
enum { W1 = T((tf_t)0), W2 = T((__float128)0), W3 = T(q + d), W4 = T(q + ld), W5 = T(-q), W6 = T(q ? q : d),
       W7 = sizeof(tf_t), W8 = T(ld) };
int use_w(void) { return W1 + W8; }
