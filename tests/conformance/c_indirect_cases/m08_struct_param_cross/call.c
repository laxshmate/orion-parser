#include "ops.h"
int call(const struct ops *o, int v) { return o->cb(v); /*@ f */ }
