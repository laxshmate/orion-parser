const int k = 3;
int x;
enum {
  P1 = __builtin_constant_p(1), P2 = __builtin_constant_p(k), P3 = __builtin_constant_p(x), P4 = __builtin_constant_p("abc"),
  P5 = __builtin_constant_p((void *)0), P6 = __builtin_constant_p(&x), P7 = __builtin_constant_p(1.5),
  P8 = __builtin_constant_p(x++), P9 = __builtin_constant_p(k) ? 10 : x, P10 = __builtin_constant_p("abc" + 1)
};
