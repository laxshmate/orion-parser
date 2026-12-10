void rel(int *);
int g;
void f2(void) { int x __attribute__((cleanup(g))) = 0; }
