typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; void f(__attribute__((vector_size(3))) __typeof__(enum { QA }) b[2]);
