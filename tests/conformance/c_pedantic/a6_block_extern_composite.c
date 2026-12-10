int a[];
void f(void) { extern int a[3]; int k = sizeof a; (void)k; }
int z = sizeof a;
