enum e { N = 8 }; struct s { enum e a; }; int x __attribute__((aligned(sizeof(((struct s *)0)->a))));
