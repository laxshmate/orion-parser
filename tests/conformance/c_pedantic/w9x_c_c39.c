typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));
int x = _Generic((__attribute__((vector_size(16))) int *)0, VI *: 1); int y; int y;
