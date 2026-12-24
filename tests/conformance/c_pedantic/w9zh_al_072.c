#define N (1 << 3)
struct z { int a; } __attribute__((aligned(N))); int k[sizeof(struct z)];
