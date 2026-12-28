struct s { int m; }; struct z { struct __attribute__((aligned(16))) s x; }; _Static_assert(__alignof__(struct z) == 4, "");
