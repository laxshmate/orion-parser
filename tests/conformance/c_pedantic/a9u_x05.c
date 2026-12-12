void f(int p) {
  enum { A = ({ while (_Generic(0, int: (p))) ; 3; }) };
}
