int f(int x) { switch (x) { case 1: while (0) { [[fallthrough]]; } case 2: return x; } return 0; }
