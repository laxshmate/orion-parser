void f(void) { _Static_assert(sizeof *({ int (*q)[4] = 0; q; }) == 15, "x"); }
