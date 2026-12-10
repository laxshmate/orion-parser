#define A 1
#define ON defined(A)
#if ON
#endif
#define F(x) defined(x)
#if F(B)
#endif
int x;
