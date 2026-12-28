struct s { int m; }; struct s __attribute__((aligned(16))) x; _Static_assert(__alignof__(x) == 16, "");
