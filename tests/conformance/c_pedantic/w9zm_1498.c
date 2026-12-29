typedef int I __attribute__((ext_vector_type(4))); I v; const I s; struct k { const I v; } c; void h(void) { ((const I){1,2,3,4}).xy[1] = 1; }
