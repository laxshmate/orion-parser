enum E : short { A }; int f(void) { switch ((enum E)1) { case 70000: return 1; } return 0; }
