typedef _Bool B4 __attribute__((ext_vector_type(4))); typedef _Bool B9 __attribute__((ext_vector_type(9))); typedef int I4 __attribute__((ext_vector_type(4))); B4 f(B4 a) { a[1] = 0; return a; }
