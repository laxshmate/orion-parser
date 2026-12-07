#define B 5
int f(int s) {
  if (s >= B) s -= B;
  return s;
}
