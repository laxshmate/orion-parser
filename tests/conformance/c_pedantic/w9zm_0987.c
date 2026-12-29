typedef float V4 __attribute__((ext_vector_type(4))); struct k { int m; } ks; int y; struct z { float ww : __builtin_convertvector(ks, V4) ? 1 : 2; };
