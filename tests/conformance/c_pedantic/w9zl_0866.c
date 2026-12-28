struct q; struct __attribute__((aligned(16))) q; struct __attribute__((packed)) q; struct q { char c; int a; }; _Static_assert(__alignof__(struct q) == 16, "");
