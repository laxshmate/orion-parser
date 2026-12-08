#include "apply.h"
int apply(fn_t cb, int v) { return cb(v); /*@ f g */ }
