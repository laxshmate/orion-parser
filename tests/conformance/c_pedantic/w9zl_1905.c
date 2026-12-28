#pragma GCC diagnostic warning "-Weverything"
typedef int b; union b { int m; long k; }; struct { int j; } __attribute__((vector_size(4 * (8 + 0 * sizeof(union b (*)(union b)))))) x;
