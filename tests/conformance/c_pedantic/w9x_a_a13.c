typedef float V __attribute__((ext_vector_type(4))); typedef int C __attribute__((ext_vector_type(4)));
V a;
int x = _Generic(__builtin_isfpclass(a, 3), C: 1);
