int f(int); int g(int); int h(int, int); void v(void);
#define F(x) f(x)
int t(int a) { return F(a) + F(F(a)) + F(1) + f(F(2)); }
