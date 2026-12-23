enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(char *restrict );
int f(a) volatile char *a; { return 0; }
