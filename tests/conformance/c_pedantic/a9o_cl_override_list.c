struct P{int x,y;}; struct Q{struct P p[2]; int z;}; struct S { char n[4]; int k; }; struct T { struct S s[2]; int z; };
enum { V = (struct Q){ .p = { {1,2},{3,4} }, .p[1].x = 5 }.p[1].y };
