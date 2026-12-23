int f(void) { static int a = ({ switch (1) { case 1: int x = 1; } 3; }); return a; }
