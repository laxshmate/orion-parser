enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
int f(int (*)(const char *));
int f(a) int (*a)(char *); { return 0; }
