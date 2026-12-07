int f(int); int g(int); int h(int, int); void v(void);
#define F(x)	f(x)
int t(int a) {
	int r =	F(a);
	return	F(r) + f(r);
}
