#pragma GCC diagnostic ignored "-Wpedantic"
struct t; int f(union t x[2], int y[sizeof(struct t *)]) { return 0; }
