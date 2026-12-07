#include "inc.h"
#include <sysh.h>
int main_fn(void) {
#if MODE == 1
  return mode1() + forced() + sysf();
#else
  return mode2();
#endif
}
const char *s = STR;
#ifdef GONE
int gone(void) { return CALLME(); }
#endif
#ifdef GONE2
int gone2(void) { return 0; }
#endif
#if X == 1
int xf(void) { return x_fn(); }
#endif
