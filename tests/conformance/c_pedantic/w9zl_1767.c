#pragma clang diagnostic error "-Wpedantic"
struct t { int b; }; struct z { int (*f)(struct t x[], struct t *); };
