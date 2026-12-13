typedef char V __attribute__((vector_size(8)));
V a;
int x = _Generic(a == a, V: 1);
