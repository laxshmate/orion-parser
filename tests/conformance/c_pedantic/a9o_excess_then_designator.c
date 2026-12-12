struct P { int x, y; }; union U { int a; struct { int p, q; } s; }; union V { int a; struct P s; }; struct Q { struct P p; int z; }; struct R { int a[2]; int z; };
enum { V = (struct P){ 1, 2, 3, .x = 4 }.x };
