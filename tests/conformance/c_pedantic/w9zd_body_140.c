int f(void) { static int a = ({ if (1) { int x = 1; } 3; }); return a; }
