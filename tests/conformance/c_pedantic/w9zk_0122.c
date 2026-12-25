int y; void f(void) { static __typeof__(*y) x = { [0 ... 2] = 1 }; }
