typedef long long V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));
V a;
int x = _Generic(a == a, C: 1);
