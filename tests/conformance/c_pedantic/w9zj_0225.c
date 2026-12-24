struct s { int m; } y; struct z { __attribute__((aligned(y.z))) int _Alignas(y.x) a[-1]; };
