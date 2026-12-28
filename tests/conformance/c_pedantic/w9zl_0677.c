struct z { int : 4, __attribute__((aligned(16))) : 3; }; _Static_assert(__alignof__(struct z) == 4, "");
