int f(int x) { switch (x) { case 1: x++; [[fallthrough, foo]]; case 2: return x; } return 0; }
