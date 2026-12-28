typedef float V4 __attribute__((ext_vector_type(4))); int g1(int); int *ip; double d; void h(int a[(__builtin_convertvector(ip, V4))->m]) { !(int){g1(1, 2)}; }
