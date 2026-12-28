#pragma clang diagnostic ignored "-Wgnu"
int f(union t x[2], int y __attribute__((aligned(_Alignof(union t *)))));
