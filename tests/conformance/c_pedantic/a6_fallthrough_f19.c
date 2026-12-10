int f(int x) { switch (x) { case 1: do { x--; [[fallthrough]]; } while (0); case 2: return x; } return 0; }
