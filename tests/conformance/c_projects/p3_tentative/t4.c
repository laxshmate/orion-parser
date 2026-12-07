extern int counter;
int dup(void);
int t4(void) { counter++; return dup() + t1(); }
int t1(void);
