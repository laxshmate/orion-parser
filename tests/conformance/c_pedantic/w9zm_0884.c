int y, *ip; void vf(void); void h(void) { y = __builtin_choose_expr(__builtin_add_overflow(1, ip, &y), 1, 1); }
