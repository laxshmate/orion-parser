#define X 1
#pragma push_macro("X")
#undef X
#define X 2
X
#pragma pop_macro("X")
X
#pragma push_macro("Y")
#define Y 3
#pragma pop_macro("Y")
Y
#pragma pop_macro("Z")
#pragma push_macro(X)
#pragma GCC poison P1 P2
int a;
#ifdef P1
#endif
P1
#define P1 9
#pragma GCC poison X
