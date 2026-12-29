struct s { int m; } sv; float fl; int y; void h(void) { _Generic(y, __attribute__((deprecated(1))) union s [fl] : 1, default: 2); }
