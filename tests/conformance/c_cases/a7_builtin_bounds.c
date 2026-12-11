int a[__builtin_choose_expr(1, 3, 1)];
int b[__builtin_popcount(7)];
int c[__builtin_classify_type(1) + 1];
int d[sizeof(int) == 4 ? __builtin_strlen("abcd") : 1];
int e[__builtin_bswap16(0x0100)];
