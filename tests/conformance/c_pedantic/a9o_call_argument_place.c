int g; int *pg; int ga[3]; struct { int a; } gs;
int f(int);
void h(int p) {
  enum { V = f(p) + 1 };
}
