typedef int *P; int f(a) __attribute__((vector_size(16))) P a; { return 0; }
