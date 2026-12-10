int f(int x) { switch (x) { case 1: for (;;) { [[fallthrough]]; } case 2: return x; } return 0; }
