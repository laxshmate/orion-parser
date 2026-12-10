int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; } return 0; }
