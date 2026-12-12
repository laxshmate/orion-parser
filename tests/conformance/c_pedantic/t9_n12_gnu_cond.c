int d1_x(void); int d2_x(void); int d3_x(void); int d4_x(void); void u1_x(int); void u2_x(int); void u3_x(int); int c(void); struct S { int a, b; };
int t(int p) {
  int x = d1_x();
  int y = p ?: ({ x = d2_x();
                  0; });
  u1_x(x);
  return y;
}
