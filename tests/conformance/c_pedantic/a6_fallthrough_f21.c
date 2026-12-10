int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; goto L; case 2: L: return x; } return 0; }
