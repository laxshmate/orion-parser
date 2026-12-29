struct q; struct s { int m; }; int y; int k __attribute__((aligned(_Generic(1, int: u, static int: 1))));
