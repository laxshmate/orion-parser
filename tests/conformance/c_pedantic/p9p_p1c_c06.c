#pragma clang diagnostic error "-Wincompatible-pointer-types"
void (*q)(int); void h(char *);
void g(void) { q = h; }
