void f(int p) {
  enum { A = ({ do ; while (__extension__ p); 3; }) };
}
