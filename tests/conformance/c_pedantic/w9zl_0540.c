#define AL(n, ...) __attribute__((aligned(n)))
int k AL(4 u);
