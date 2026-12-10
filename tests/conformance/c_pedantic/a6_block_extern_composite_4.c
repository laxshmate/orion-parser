int a[];
void f(void) {
  extern int a[3];
}
int z = sizeof a;
