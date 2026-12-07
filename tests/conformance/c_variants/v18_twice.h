#if MODE == 1
int mode1(int);
#define MCALL mode1
#else
#define MCALL g
#endif
