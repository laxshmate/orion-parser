struct z { __attribute__((aligned(16))) int : 4; int a; }; _Static_assert(__alignof__(struct z) == 4, "");
