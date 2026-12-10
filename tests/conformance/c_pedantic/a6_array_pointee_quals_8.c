void f1(const int (*m)[3]); void f2(int (*m)[3]); void f3(const int (*m)[4]); void f4(volatile int (*m)[3]);
void f5(const int (**m)[3]);
int g[2][3]; const int cg[2][3]; int (*pp)[3];
void t5(void) { f5(&pp); }
