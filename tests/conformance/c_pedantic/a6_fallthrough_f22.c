int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; int y = 0; case 2: return x; } return 0; }
