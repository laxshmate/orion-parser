#pragma clang diagnostic error "-Wpedantic"
int t; void f(int x __attribute__((aligned(sizeof(struct t)))), union t y);
