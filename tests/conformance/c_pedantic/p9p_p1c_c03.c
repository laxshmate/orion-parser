#pragma GCC diagnostic error "-Wincompatible-pointer-types-discards-qualifiers"
int g(const char *c) { char *p = c; return p != 0; }
