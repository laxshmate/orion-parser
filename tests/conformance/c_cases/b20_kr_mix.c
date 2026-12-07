int g();
f(a, b) register int a; double b; { return g(a) + (int)b; }
g(n) { if (n) return f(n - 1, 1.0); return 0; }
k(c) char c; { switch (c) { case 'a': return g(c); case 'b': do c++; while (c < 'z'); } return 0; }
