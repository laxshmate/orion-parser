enum { N = 8 }; struct z { int a; } __attribute__((aligned(N))); void f(struct z *p) { switch (1) { case sizeof(struct z): ; } }
