struct q; struct __attribute__((aligned(16))) q; struct q { int a; }; _Static_assert(__alignof__(struct q) == 16, "");
