int f(int, ...);
#define F(a, ...) f(a, ##__VA_ARGS__)
#define G(fmt, args...) f(fmt, ## args)
int use(void) { return F(1) + F(2, 3) + G(4) + G(5, 6, 7); }
