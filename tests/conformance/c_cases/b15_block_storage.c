int f(void);
void t(void) {
  static s;
  register r = 1;
  auto a = 0;
  const c = 2;
  volatile v = 3;
  s = r + a + c + v + f();
  { extern ex; ex = f(); }
}
int ex;
