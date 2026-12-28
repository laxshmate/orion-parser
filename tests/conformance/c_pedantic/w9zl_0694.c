struct s { int m; }; enum { QQ = sizeof(_Atomic(struct s * __attribute__((aligned, aligned(u))) [])) };
