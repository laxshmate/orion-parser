int g(int); void f(void){ int (*p)() = g; void (*q)() = g; }
