struct s { int m; }; int f(x) __attribute__((aligned(u))) enum s x; { return 0; }
