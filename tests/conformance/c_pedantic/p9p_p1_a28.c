#pragma GCC diagnostic error "-Wincompatible-function-pointer-types"
#pragma GCC diagnostic ignored "-Wincompatible-function-pointer-types"
void (*q)(int); void h(char *);
void g(void) { q = h; }
