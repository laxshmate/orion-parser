int f(int x) { switch (x) { case 1: if (x) { x++; } else { [[fallthrough]]; } case 2: return x; } return 0; }
