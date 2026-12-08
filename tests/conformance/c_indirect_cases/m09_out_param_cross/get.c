#include "get.h"
static int f(int x) { return x + 1; }
void get(fn_t *out) { *out = f; }
