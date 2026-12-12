void f(int p) {
  enum { A = ({ if (__extension__ (p)) ; 3; }) };
}
