int f(int x, int y) { switch (y) { case 1: switch (x) { case 3: x++; [[fallthrough]]; } return 1; case 2: return x; } return 0; }
