int f(void) { static int a = ({ do int x = 1; while (0); 3; }); return a; }
