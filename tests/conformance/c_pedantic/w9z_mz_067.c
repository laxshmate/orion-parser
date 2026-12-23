typedef int *P; int f(a) P a __attribute__((vector_size(16))); { return 0; }
