enum t { A0 = 8 }; typedef int t; void h(void) { int x __attribute__((vector_size(_Alignof(enum t)))); }
