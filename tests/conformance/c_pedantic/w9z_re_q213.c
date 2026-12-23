enum e { E0 }; struct s { int x; }; typedef int V __attribute__((vector_size(16)));
struct s f(void) { struct s r = {0}; return r; }
