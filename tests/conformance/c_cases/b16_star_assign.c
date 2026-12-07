*p = 0;
*q, **qq;
int f(int);
void t(void) {
  int *r = p;
  *r = 0;
  *p = f(1);
  **qq = f(*q);
  *r++ = f(2);
}
