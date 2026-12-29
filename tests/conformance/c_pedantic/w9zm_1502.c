typedef int I __attribute__((ext_vector_type(4))); I v; const I s; struct k { const I v; } c; void h(void) { c.xy = v.xy; }
