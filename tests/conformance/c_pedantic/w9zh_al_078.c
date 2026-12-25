struct z { struct { int a; } __attribute__((aligned(sizeof(double)))) b; char c; }; int k[sizeof(struct z) == 16 ? 1 : -1];
