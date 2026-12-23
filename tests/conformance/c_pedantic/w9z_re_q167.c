enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(const V *); int f(a) V *a; { return 0; }
