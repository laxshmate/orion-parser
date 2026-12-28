struct s { int m; }; struct __attribute__((aligned(16))) s x; _Static_assert(__alignof__(struct s) == 4, "");
