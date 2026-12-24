int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(void (*p)(void)) { printf("%p", p); }
