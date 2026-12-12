struct B { unsigned a : 3; int s : 4; }; int g; void f(int p) { }
void h(int p) {
  enum { V = ({ int a = 1; a = 2; a; }) };
}
