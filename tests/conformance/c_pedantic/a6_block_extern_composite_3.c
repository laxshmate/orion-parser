void f(void) { extern int q[3]; enum { K = sizeof q }; }
extern int q[];
int z = sizeof q;
