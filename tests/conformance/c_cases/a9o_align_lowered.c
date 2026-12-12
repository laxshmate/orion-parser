int r7 [[gnu::aligned(1)]];
long r8 __attribute__((aligned(2))) __attribute__((aligned(1)));
struct S { char c; int a __attribute__((aligned(1))); };
enum { A = _Alignof(r7), B = _Alignof(r8), C = sizeof(struct S), D = __builtin_offsetof(struct S, a) };
int use(void) { return A + B + C + D; }
