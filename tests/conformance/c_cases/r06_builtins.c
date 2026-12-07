int f(void); int g(void);
struct S { int a[10]; int b; };
int b1(void) { return __builtin_types_compatible_p(int, long) + __builtin_types_compatible_p(__typeof__(f()), int); }
int b2(void) { return __builtin_choose_expr(1, f(), g()); }
int b3(void) { return __builtin_constant_p(f()); }
unsigned long b4(int i) { return __builtin_offsetof(struct S, a[f()]); }
long b5(void) { return __builtin_expect(f(), 0); }
unsigned long b6(void) { return sizeof(f()) + _Alignof(int) + sizeof g(); }
int b7(void) { __typeof__(f()) v = g(); return v; }
int b8(void) { return __builtin_choose_expr(0, f(), __builtin_choose_expr(1, g(), f())); }
