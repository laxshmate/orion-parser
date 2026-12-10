int f(int, ...);
#define F(a, ...) f(a __VA_OPT__(,) __VA_ARGS__)
int use(void) { return F(1) + F(2, 3) + F(4, 5, 6); }
