typedef int a; union a { int m; long k; }; typedef int X __attribute__((aligned(sizeof(_Atomic(const union a)))));
