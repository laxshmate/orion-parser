int f(a) __attribute__((section("x"), aligned(16))) int a; { return a; }
