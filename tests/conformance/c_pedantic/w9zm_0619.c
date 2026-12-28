struct s { int m; } sv; int y; struct q; struct z { __attribute__((aligned(y.m))) struct { int a __attribute__((aligned(sizeof(struct q)))); }; };
