typedef short V __attribute__((vector_size(8))); typedef short C __attribute__((vector_size(8)));
V a;
int x = _Generic(1 >= a, C: 1);
