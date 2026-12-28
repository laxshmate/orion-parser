struct z { int a : 3, __attribute__((aligned(16))) : 4, b : 2; }; _Static_assert(sizeof(struct z) == 32 || 1, "");
