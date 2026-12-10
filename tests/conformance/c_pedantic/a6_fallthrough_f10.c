int f(int x) { switch (x) { case 1: return 1; [[fallthrough]]; x++; case 2: return x; } return 0; }
