void f(void) { int a[2.5] __attribute__((aligned(4), section("a"), aligned(08))); }
