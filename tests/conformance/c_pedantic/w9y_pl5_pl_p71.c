struct S { int m[2]; int n; } s; int x = (&s.m[1] < &s.n);
