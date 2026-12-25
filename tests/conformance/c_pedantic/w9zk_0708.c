struct s { int a; } sv; int f(a) __attribute__((ext_vector_type(u))) char a[(int)sv]; { return 0; }
