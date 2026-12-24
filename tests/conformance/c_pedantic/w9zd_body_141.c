int f(void) { static int a = ({ for (int i = 0; i < 1; i++) ; 3; }); return a; }
