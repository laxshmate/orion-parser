struct s { int m; }; enum { QQ = sizeof(__typeof__(struct s [-1] __attribute__((aligned(4))))) };
