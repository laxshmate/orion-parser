int f(void) { static int a = ({ L: int x = 1; 3; }); return a; }
