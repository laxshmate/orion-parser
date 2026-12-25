struct s { int a; } sv; int f(a, x) int a; __attribute__((ext_vector_type(u))) char x[(int)sv]; { return 0; }
