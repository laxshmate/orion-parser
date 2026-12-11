int f(int a[sizeof(struct S { int x; })]) { struct S s = { 1 }; return s.x + a[0]; }
