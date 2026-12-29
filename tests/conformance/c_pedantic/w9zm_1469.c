typedef float V4 __attribute__((ext_vector_type(4))); V4 v4; int f(void a, __attribute__((vector_size(3))) int b[1.5]);
