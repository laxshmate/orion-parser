#pragma GCC diagnostic error "-Wpointer-sign"
int g(unsigned *u) { int *i = u; return i != 0; }
