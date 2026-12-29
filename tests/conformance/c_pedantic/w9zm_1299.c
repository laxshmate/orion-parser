typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; void h(void) { void f(__attribute__((vector_size(3))) _Atomic(enum { QA }) b[2]); }
