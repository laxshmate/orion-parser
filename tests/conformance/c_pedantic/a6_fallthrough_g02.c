int f(int x) { switch (x) { case 1: if (0) { [[fallthrough]]; } x++; case 2: return x; } return 0; }
