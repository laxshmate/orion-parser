void rel(int *);
int g;
void f3(void) { __attribute__((cleanup(nope))) int x = 0; }
