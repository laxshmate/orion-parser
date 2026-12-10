int x = 5;
static int s = 7;
int f(void) {
  extern int x;
  extern int y;
  static int z = 1;
  { extern int x; x++; }
  return x + y + z + s;
}
int y = 2;
int g(void) { extern int s; return s; }
