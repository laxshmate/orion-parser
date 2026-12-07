inline int sq(int v) { return v * v; }
__attribute__((noinline)) static int h(int v) { return sq(v); }
int __attribute__((used)) k(void) { return h(2); }
int m(void) __attribute__((cold));
int m(void) { for (;;) { if (k()) break; } return 0; }
static q;
const c = 3;
extern e;
__attribute__((unused)) u1;
_Thread_local tl;
volatile vv;
inline in1() { return sq(1); }
_Noreturn void nr(void) { for (;;) m(); }
static inline si() { do { h(1); } while (0); return in1(); }
int use(void) { return si() + q + c + u1 + tl + vv; }
