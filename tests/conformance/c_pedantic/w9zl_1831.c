#pragma GCC diagnostic ignored "-Wpedantic"
struct t { int b; }; struct z { struct __attribute__((packed)) t { char c; int a; } i; int x __attribute__((unused, aligned(sizeof(t)))); };
