enum { N = 8 }; struct z { int a : N; }; int k[sizeof(struct z)];
