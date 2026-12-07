int add(int a, int b) { return a + b; }
int (*sel(int k))(int, int) { return add; }
(*sel2(k))() { return 0; }
int use(void) { return sel(1)(2, 3) + (*sel2(0))(); }
