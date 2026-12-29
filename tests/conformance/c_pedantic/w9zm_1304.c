typedef int V __attribute__((vector_size(16))); V v; int *ip; void *vp; int x __attribute__((aligned(__real__ v)));
