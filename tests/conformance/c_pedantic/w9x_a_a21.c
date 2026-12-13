typedef long long V __attribute__((ext_vector_type(2))); typedef long C __attribute__((ext_vector_type(2)));
V a;
int x = _Generic(a == a, C: 1);
