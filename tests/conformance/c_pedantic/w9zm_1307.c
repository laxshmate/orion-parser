typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; void h(void) { __real__ ip; __real__ *vp; }
