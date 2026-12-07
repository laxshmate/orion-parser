// ORIGIN-D: CMD(x)=f(x) CONST=g(3)
int f(int); int g(int); int h(int, int); void v(void);
int t(int a) { return CMD(a) + CONST; }
