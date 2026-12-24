enum { N = 8 }; struct z { int a; } __attribute__((aligned(N))); _Static_assert(sizeof(struct z) == 8, "");
