typedef unsigned char V __attribute__((ext_vector_type(4))); typedef char C __attribute__((ext_vector_type(4)));
V a;
int x = _Generic(a && a, C: 1);
