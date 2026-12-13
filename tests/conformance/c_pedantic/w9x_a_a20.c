typedef float V __attribute__((ext_vector_type(3))); typedef long C __attribute__((ext_vector_type(3)));
V a; C c;
void f(void) { c = a > a; }
