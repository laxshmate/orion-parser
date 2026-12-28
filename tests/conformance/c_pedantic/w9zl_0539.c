#define AL(n, ...) __attribute__((aligned(n)))
int k = sizeof(int AL(4 u));
