#define AL(n, ...) __attribute__((aligned(n)))
int k = sizeof(int[-1] AL(4 u));
