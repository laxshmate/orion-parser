_Static_assert(__alignof__(int) == 4, ""); int a, __attribute__((aligned(16))) c; _Static_assert(__alignof__(a) == 4 && __alignof__(c) == 16, "");
