int s1(void); int s2(void); int s3(void); int s4(void); int s5(void);
void t1(void) {
  if (__builtin_choose_expr(1, 0, 1)) s1();
  if (__builtin_popcount(0)) s2();
  if (__builtin_strlen("")) s3();
  if (__builtin_classify_type(1) == 1) s4(); else s5();
}
