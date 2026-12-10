void rel(int *);
int g;
void f1(void) { int x __attribute__((cleanup(release))) = 0; }
