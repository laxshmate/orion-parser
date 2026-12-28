typedef struct b { int m, k; } b, *Pb;
typedef int X __attribute__((aligned(sizeof(__typeof__(struct b)))));
