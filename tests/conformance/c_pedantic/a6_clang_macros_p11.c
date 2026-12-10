#define P packed
#if !__has_attribute(P)
#error expanded
#endif
int x;
