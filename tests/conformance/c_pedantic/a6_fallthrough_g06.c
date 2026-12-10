int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; case 2: x++; [[fallthrough]]; case 3: x++; [[fallthrough]]; } return 0; }
