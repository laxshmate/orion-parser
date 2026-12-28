struct s { int m; }; void h(void) { struct __attribute__((aligned(3))) s x; }
