#pragma GCC dependency "p17_poison_dep.c"
#pragma GCC dependency "nonexist.h"
#pragma GCC dependency "p08_inc.h" extra text
#pragma GCC system_header
int x;
#pragma once
#pragma GCC error "boom"
int y;
