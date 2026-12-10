int f(int x) { switch (x) { case 1: if (x) { [[fallthrough]]; } else { x--; } case 2: return x; } return 0; }
