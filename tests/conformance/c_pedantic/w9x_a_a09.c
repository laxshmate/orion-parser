typedef double V __attribute__((ext_vector_type(2))); typedef long long C __attribute__((ext_vector_type(2)));
V a;
int x = _Generic(a || 1, C: 1);
