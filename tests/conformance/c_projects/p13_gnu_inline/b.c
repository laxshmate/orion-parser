#include "decl.h"
int g_ext(int x) { return x + 100; }
int c_inl(int x) { return x * 200; }
int d_two(int x) { return x - 200; }
int use_b(void) { return g_ext(2) + c_inl(2) + g_plain(2) + c_ext(2) + d_one(2) + d_two(2); }
