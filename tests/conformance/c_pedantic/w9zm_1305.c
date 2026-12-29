typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; int k = sizeof(__real__ v);
