void f(int p) {
  enum { A = __extension__ _Generic(0, int: p) };
}
