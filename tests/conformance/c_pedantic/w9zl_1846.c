enum t { A0 = 8 }; typedef int t; int f(enum t { A } *x, int y __attribute__((assume_aligned(_Generic("struct t", char *: 8)))));
