enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(volatile char *);
int f(a) char *restrict a; { return 0; }
