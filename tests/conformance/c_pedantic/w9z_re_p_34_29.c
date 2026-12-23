enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(const int (*)(void));
int f(a) int (*a)(void); { return 0; }
