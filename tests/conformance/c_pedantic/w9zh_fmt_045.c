#pragma GCC diagnostic error "-Wformat-pedantic"
int scanf(const char *, ...); void f(int **p) { scanf("%p", p); }
