int g(void);
int k(int);
(*fp())();
arr[sizeof(g())];
int (*fp())() { return 0; }
void t(void) {
  int b[sizeof(g())];
  b[0] = k(sizeof(g()));
  arr[sizeof(k(1))] = (*fp())();
  for (int i = 0; i < (int)sizeof(b); i++) b[i] = g();
}
