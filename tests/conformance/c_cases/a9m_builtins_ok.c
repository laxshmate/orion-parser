/* what Clang accepts: library functions defined or redeclared with any type, a builtin declared with its own
   prototype, static functions and objects, an overloadable function, parenthesized callees, other kinds of names */
int printf(const char *f, ...) { return 0; }
void *memcpy(void *d, const void *s, unsigned long n) { return d; }
int abs(int x) { return x < 0 ? -x : x; }
int strlen(int);
long labs(long);
int __builtin_abs(int);
long __builtin_labs(long);
void __builtin_abort(void);
unsigned long long __rdtsc(void);
static unsigned long long __rdtscp(unsigned *p) { return 0; }
static int __builtin_clz(unsigned x) { return 0; }
static int __builtin_ffs;
typedef int __builtin_popcount;
struct __builtin_parity { int __builtin_ctz; };
int __attribute__((overloadable)) __builtin_bswap32(long x) { return 0; }
int g(int x) {
  int __builtin_trap = x;
  unsigned long long __rdtsc(void);
  return (__builtin_abs)(x) + __builtin_labs(x) + __builtin_trap + (int)__rdtsc();
}
