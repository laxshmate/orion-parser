#define FEATURE_A
#define HAS(x) defined(x)
#if HAS(FEATURE_A)
int yes = 1;
#endif
#define ON defined(FEATURE_A) && !defined(FEATURE_B)
#if ON
int on = 1;
#endif
int f(void) { return yes + on; }
