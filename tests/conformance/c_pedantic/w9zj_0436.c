#pragma GCC diagnostic ignored "-Wpedantic"
int x[0] __attribute__((aligned(1 ?: 8)));
#pragma GCC diagnostic error "-Wpedantic"
int y __attribute__((aligned(1 ?: 8)));
