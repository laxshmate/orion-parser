void f(int p) {
  enum { A = _Generic(0, int: (p)) };
}
