enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(struct s *);
int f(a) const struct s *a; { return 0; }
