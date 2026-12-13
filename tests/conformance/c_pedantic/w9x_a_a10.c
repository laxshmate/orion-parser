typedef double V __attribute__((vector_size(16))); typedef long long C __attribute__((vector_size(16)));
V a;
int x = _Generic(a != 1, C: 1);
