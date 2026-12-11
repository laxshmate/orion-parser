int g(void); void f(void){ int a[4] = { [g()] = 1 }; }
