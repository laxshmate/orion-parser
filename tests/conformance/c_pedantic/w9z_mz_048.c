int f(a, b) __attribute__((constructor("x"))) int a, b; { return 0; }
