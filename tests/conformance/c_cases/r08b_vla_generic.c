int f(void);
int v10(int n) { return _Generic((int(*)[n])0, int(*)[f()]: 1, default: 2); }
