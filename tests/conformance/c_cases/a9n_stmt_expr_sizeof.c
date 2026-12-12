// CLANG-FLAGS: -fgnu-keywords
/* audit9 N (D1): the names a GNU statement expression declares give the type of its value - locals, typedefs,
   tags, nested blocks, shadowing - so sizeof of it is a constant in enumerators, static assertions, array
   bounds, case labels and bit-field widths. */
int k;
void f(char p, int v) {
  char c;
  enum {
    E1 = sizeof ({ int k = 0; k; }),
    E2 = sizeof ({ int (*q)[4] = 0; *q; }),
    E3 = sizeof *({ int (*q)[4] = 0; q; }),
    E4 = sizeof ({ typedef long T; T t = 0; t; }),
    E5 = sizeof ({ struct S { char c[7]; } s; s; }),
    E6 = sizeof ({ int k = 0; { double k = 0; } k; }),
    E7 = sizeof ({ long long k = 0; k; }),
    E8 = sizeof ({ int j = 0; c; }),
    E9 = sizeof ({ enum { Q = 3 } e = Q; e; }),
    E10 = sizeof ({ int m = 0; ({ long n = 0; n; }); }),
    E11 = sizeof ({ double a[3]; a; }),
    E12 = sizeof ({ struct P { char a; long b; } t; t.b; }),
    E13 = sizeof (__typeof__(({ short s = 0; s; }))),
    E14 = sizeof ({ long p = 0; p; }),
    E15 = sizeof ({ int k = 0; L: k; }),
    E16 = sizeof ({ short s = 0; s; }),
    E17
  };
  _Static_assert(sizeof ({ long double d = 0; d; }) > 8, "ld");
  int a[sizeof ({ char k = 0; k; }) * 3];
  _Static_assert(sizeof a == 12, "a");
  struct B { unsigned b : sizeof ({ char k = 0; k; }) * 3; int : sizeof ({ short s = 0; s; }); } x = { 7 };
  switch (v) {
  case sizeof ({ char k = 0; k; }): break;
  case sizeof ({ long k = 0; k; }): break;
  }
  (void)a; (void)x; (void)p;
}
