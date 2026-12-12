struct P{int x,y;}; struct Q{struct P p[2]; int z;}; struct S { char n[4]; int k; }; struct T { struct S s[2]; int z; };
enum { V = (struct Q){ .p[0] = (struct P){1,2}, .p[0].y = 9 }.p[0].x };
