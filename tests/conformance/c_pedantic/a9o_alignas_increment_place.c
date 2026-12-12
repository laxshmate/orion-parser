int g; int *pg; int ga[3]; struct { int a; } gs;
int f(int);
void h(int p) {
  _Alignas(g++ + 1) int al;
}
