typedef int T;
int x;
int f(T);
int f2(T x);
f3(T);
T;
T (z);
void use(void) {
  T;
  T (y);
  y = (T)(x);
  y = f(y) + f2((T)x) + f3(y);
  T (*fp)(T) = f;
  y = fp(z);
  { int T = 2; T; T = f(T); }
  T w = 1;
  if (w) y = f(w);
}
int f(T a) { return a; }
int f2(T x) { if (x) return f(x); return 0; }
f3(T q) { switch (q) { case 1: return f(q); default: return 0; } }
