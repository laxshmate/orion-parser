int f(void);
__attribute__((aligned(8))) al1;
_Alignas(8) al2;
static __attribute__((unused)) int u2(void) { return f(); }
int __attribute__((weak)) wk(void) { return u2(); }
void t(void) {
  __attribute__((unused)) int z = f();
  __attribute__((aligned(4))) int y = wk();
  if (al1 + al2 + z + y) f();
}
