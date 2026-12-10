int f(int);
int a(int, char *, int (*)(void), int b[]) { return b[0]; }
int c(const int) { return 0; }
int d(int [3]) { return f(1); }
int e(int (int)) { return 0; }
int (*(*getget(long))(void))(int) { return 0; }
int use(void) { int x[3] = {0}; return a(1, 0, 0, x) + c(1) + d(x) + e(0); }
