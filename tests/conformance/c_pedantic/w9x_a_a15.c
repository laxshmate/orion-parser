typedef float V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));
V a;
int x = _Generic(__builtin_isfpclass(a, 3), C: 1);
