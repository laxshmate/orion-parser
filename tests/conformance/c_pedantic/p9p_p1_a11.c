#pragma GCC diagnostic error "-Wincompatible-pointer-types"
int g(void) { int x; char *p = &x; return p != 0; }
