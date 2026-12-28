typedef int I4 __attribute__((ext_vector_type(4))); void h(void) { __typeof__(((struct { int v; }){1}).v.sF) z; }
