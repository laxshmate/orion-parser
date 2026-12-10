const int N = 4;
int f(void) {
  int a[N];
  static const int M = 3;
  int b[M + 1];
  enum { K = sizeof(a) };
  return sizeof b + K;
}
