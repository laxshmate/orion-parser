int f(int);
__typeof(f(1)) a;
__typeof__(a) a2;
__int128 big;
unsigned __int128 ubig;
__int128_t t128;
__uint128_t u128;
typedef unsigned __int128 u128_t;
__signed short ss;
__signed__ char sc;
__thread int tls;
static __thread int tls2;
__complex__ double z1;
__complex float z2;
double _Complex z3;
__const int ci = 1;
int *__restrict rp;
__volatile int vi;
static __inline int inl(int x) { return x + 1; }
int bin = 0b101;
_Float16 half;
__float128 quad;
int use(void) {
  u128_t w = 3;
  int al = __alignof(int) + __alignof__(ci);
  __attribute((unused)) int unused = 0;
  return (int)w + al + inl(ci) + f(bin) + (int)(big + ubig + t128 + u128) + tls + tls2 + vi + ss + sc + (int)__real__ z1;
}
