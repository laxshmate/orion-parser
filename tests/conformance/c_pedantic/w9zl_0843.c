struct s { int m; }; struct z { struct __attribute__((aligned(3))) s x[-1]; };
