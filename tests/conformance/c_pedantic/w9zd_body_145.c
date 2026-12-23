int f(void) { static int a = ({ if (0) int x; 3; }); return a; }
