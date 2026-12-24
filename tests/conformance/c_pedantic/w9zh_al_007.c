enum { N = 8 }; struct z { int a; } __attribute__((aligned(N))); struct y { struct z q; char c; }; enum { S = sizeof(struct y) };
