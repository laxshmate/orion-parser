int f(a) __attribute__((vector_size(8))) char a; { return a[9]; }
