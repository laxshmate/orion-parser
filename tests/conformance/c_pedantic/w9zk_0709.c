struct s { int a; } sv; int f(a) __attribute__((aligned(u))) char a[(int)sv]; { return 0; }
