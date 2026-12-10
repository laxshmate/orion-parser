int g(int); void f(void){ int (*p)(int) = &g; int (*q)(int) = g; long (*r)(int) = &g; }
