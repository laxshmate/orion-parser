#include "p.h"
static int fa(int x) { return x + 1; }
static int fb(int x) { return x + 2; }
fn_t pick(int n) { return n ? fa : fb; }
