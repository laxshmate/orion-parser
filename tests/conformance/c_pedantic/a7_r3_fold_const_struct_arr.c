static const struct { int a[3]; } cs = { { 7, 8, 9 } };
enum { L1 = cs.a[2], L2 = *cs.a };
