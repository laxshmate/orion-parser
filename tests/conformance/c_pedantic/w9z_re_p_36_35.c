enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(const struct s *);
int f(a) struct s *a; { return 0; }
