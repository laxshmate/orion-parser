struct z { int a : 3, __attribute__((aligned(16))) b : 4; }; _Static_assert(__alignof__(struct z) == 16, "");
