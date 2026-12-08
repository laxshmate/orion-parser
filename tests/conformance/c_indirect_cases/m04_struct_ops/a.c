#include "ops.h"
static int fa(int x) { return x + 1; }
const struct ops A = { fa };
int call_a(int v) { return A.cb(v); /*@ fa fb */ }
