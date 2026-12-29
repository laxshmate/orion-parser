typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; void f(_Atomic(enum { QA }) *b __attribute__((vector_size(3))));
