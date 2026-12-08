#include "ops.h"
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static int c(int x) { return x + 3; }
const fn_t table[3] = { a, b, c };
int total(int x) { return x; }
