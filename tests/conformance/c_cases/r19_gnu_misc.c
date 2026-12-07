int f(void) __attribute__((noinline));
int g(int) __asm__("g_real");
struct E {};
int m1(void) { __extension__ int x = f(); __auto_type y = g(x); return y; }
int m2(void) { struct E e = {}; int z[2] = {}; (void)e; (void)z; return __builtin_expect(!!f(), 1) ? g(1) : 0; }
int m3(int a) { return a ? : f(), g(a); }
static int __attribute__((unused)) m4(void) { return f(); }
