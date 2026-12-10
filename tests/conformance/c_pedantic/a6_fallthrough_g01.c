int f(int x) { switch (x) { case 1: return 1; [[fallthrough]]; } return 0; }
