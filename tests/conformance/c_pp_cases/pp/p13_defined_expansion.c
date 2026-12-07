#define D defined(X)
#define X
#if D
yes1
#endif
#define E defined
#if E X
yes2
#endif
#define F(n) defined(n)
#if F(X)
yes3
#endif
#if defined X && defined(X) && defined (X)
yes4
#endif
