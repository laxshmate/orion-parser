#pragma clang diagnostic error "-Wpedantic"
struct t { int b; }; int *f(int *a, int *b) __attribute__((assume_aligned(_Generic("union t {", char *: 8))));
