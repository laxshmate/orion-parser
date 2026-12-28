enum u { U0 = 4 }; struct t { enum u e; }; int f(int x __attribute__((assume_aligned(_Generic("\"struct t", char *: 8)))));
