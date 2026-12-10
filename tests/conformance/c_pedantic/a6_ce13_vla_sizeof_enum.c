const int N = 4;
int f(void) {
  int a[N];
  enum { K = sizeof(a) };
  return K;
}
