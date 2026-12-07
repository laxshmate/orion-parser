// MACROS: HA A
int f(int); int g(int); int h(int); void v(void);
#include "v17_hdr.h"
int t(int x) {
#ifdef A
    x = f(x);
#endif
    return HCALL(x);
}
