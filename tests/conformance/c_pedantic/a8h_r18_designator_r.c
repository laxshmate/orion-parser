enum { E = 2 }; void f(void){ int a[4] = { [E] = 1, [3 ... 2] = 2 }; }
