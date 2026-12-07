int f(int); int g(int); int h(int, int); void v(void);
#define X(a) f(a);
void t(void) {
#include "o14_list.def"
}
#undef X
#define X(a) + g(a)
int u(void) { return 0
#include "o14_list.def"
    ; }
