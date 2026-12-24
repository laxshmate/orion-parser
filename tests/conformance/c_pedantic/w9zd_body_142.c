int f(void) { static int a = ({ int x = 1; x; }); return a; }
