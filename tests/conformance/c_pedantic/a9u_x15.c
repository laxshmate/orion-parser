void f(int p) {
  enum { A = ({ switch (__extension__ (p)) { default: ; } 3; }) };
}
