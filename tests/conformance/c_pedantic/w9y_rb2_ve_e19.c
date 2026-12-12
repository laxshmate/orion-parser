int f(int p) { int x = p ?: ({ return 2; 3; }); return x; }
