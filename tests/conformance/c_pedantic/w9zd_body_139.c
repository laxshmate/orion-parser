int f(void) { static int a = ({ { int x = 1; } 3; }); return a; }
