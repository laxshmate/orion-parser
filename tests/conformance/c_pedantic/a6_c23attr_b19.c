int f(int x) { switch (x) { case 1: x++; [[deprecated]]; case 2: return x; } return 0; }
