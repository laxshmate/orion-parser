struct s { int w : 3; } sv; void h(void) { __typeof__(sv.w) x = 1; }
