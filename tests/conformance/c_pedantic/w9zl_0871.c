struct s { int m; }; __attribute__((aligned(16))) struct s x; _Static_assert(__alignof__(x) == 16, "");
