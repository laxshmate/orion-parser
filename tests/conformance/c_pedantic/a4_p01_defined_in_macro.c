#define FEATURE_A 1
#define HAS(x) defined(x)
#if HAS(FEATURE_A) && !defined FEATURE_B
int a_only = 1;
#endif
#define BOTH (defined(FEATURE_A) && defined(FEATURE_B))
#if BOTH
int both = 1;
#else
int notboth = 1;
#endif
int f(void) { return a_only + notboth; }
