int f(int); int g(int); int h(int, int); void v(void);
#define DEFUN(name, expr) int name(int a) { return expr; }
#define TWO_FUNCS int p1(int a) { return f(a); } int p2(int a) { return g(a); }
DEFUN(d1, f(a) + 1)
DEFUN(d2, g(f(a)))
TWO_FUNCS
