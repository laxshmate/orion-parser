int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; } switch (x) { case 2: [[fallthrough]]; case 3: return x; } return 0; }
