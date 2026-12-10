int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; default: return x; } return 0; }
