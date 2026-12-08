#include "h.h"
fn_t hook;
int fire(int v) { return hook ? hook(v) : 0; /*@ f */ }
