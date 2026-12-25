#define AL(n) __attribute__((aligned(n)))
int x AL(4 8);
