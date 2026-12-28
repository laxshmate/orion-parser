typedef int I4 __attribute__((ext_vector_type(4))); struct w { I4 v; }; void h(void) { __typeof__(((struct w){{1,2,3,4}}).v.sF) z; }
