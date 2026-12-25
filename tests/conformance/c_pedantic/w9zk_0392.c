struct s { int a; }; union u { int a; }; int x __attribute__((aligned(sizeof(struct s)))), y __attribute__((aligned(sizeof(union u))));
