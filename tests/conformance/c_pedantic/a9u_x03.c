void f(int p) {
  enum { A = ({ if (_Generic(0, int: (p))) ; 3; }) };
}
