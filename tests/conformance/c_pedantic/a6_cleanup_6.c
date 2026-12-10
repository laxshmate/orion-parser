void rel(int *);
int g;
void f4(void) { int x __attribute__((cleanup(rel))) = 0; }
