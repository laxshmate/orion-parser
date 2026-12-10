void rel(int *);
int g;
void f5(void) { int x __attribute__((__cleanup__( rel2 ))); }
