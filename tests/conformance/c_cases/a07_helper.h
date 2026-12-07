#ifndef A07_HELPER_H
#define A07_HELPER_H
int base(void);
static inline int helper_inline(int v)
{
    return v + base();
}
#endif
