struct z { int a, __attribute__((aligned(16))) c; }; _Static_assert(__builtin_offsetof(struct z, c) == 16 && __builtin_offsetof(struct z, a) == 0, "");
