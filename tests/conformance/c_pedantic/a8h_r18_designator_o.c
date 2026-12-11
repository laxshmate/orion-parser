void f(void){ int a[4] = { [sizeof(int)] = 1, [0 ? 1 : 2] = 2 }; }
