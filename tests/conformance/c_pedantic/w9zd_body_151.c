int f(void) { static int a = ({ int k = 0; if (k == 0) int x = 1; k + 3; }); return a; }
