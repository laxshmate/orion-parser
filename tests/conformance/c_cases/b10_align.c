int f(void); int g(void);
struct S { _Alignas(8) int a; int b : 3; int : 0; unsigned c : sizeof(int); _Alignas(long) char d; };
_Static_assert(sizeof(struct S) > 0, "file");
void t(void) {
  _Alignas(16) int x = f();
  _Alignas(long) char y;
  _Alignas(sizeof(g())) int z = 0;
  int n = _Alignof(int) + __alignof__(x) + __alignof__(f()) + sizeof(g());
  _Static_assert(_Alignof(int) == 4, "ok");
  struct { _Static_assert(1, "m"); int q; unsigned w : sizeof(f()); } st;
  if (__alignof__(int[f()])) n++;
  y = z + n + st.q;
}
void t2(int n) {
  struct L { unsigned bw : sizeof(g()) * 2; } l;
  _Alignas(struct S) char buf[sizeof(struct S)];
  n = _Alignof(char[g()]);
  l.bw = buf[0] + n;
}
