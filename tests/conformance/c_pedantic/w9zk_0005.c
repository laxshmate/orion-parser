struct s { int a; }; int x __attribute__((aligned(sizeof(enum s *))));
